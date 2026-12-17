"""Non-blocking GRBL 1.1 send/response transport. One line in flight except the bounded aiming pulse."""
import math
import re
import time
from PyQt5.QtCore import QObject, QTimer, pyqtSignal, QIODevice

try:
    from PyQt5.QtSerialPort import QSerialPort
except ImportError:
    QSerialPort=None


def command(raw):
    # Realtime bytes are interpreted even inside comments by the UART ISR.
    line=re.sub(r'\([^()]*\)|;.*','',raw).strip().upper().replace('\t',' ')
    if not line or line=='%':
        return ''
    if not re.fullmatch(r'[A-Z0-9 $#=+./*-]+',line) or (line!='$$' and line.count('$')>1):
        raise ValueError('Недопустимый символ или команда реального времени в строке.')
    line=line.replace(' ','')
    if len(line)>79:
        raise ValueError('Команда длиннее 79 знаков.')
    return line


def triple(text):
    xyz=tuple(map(float,text.split(',')))
    if len(xyz)!=3 or not all(map(math.isfinite,xyz)):
        raise ValueError('Некорректные координаты GRBL')
    return xyz


class Controller(QObject):
    changed=pyqtSignal()
    message=pyqtSignal(str)
    finished=pyqtSignal(str,bool)
    accepted=pyqtSignal(int)
    invalidated=pyqtSignal()

    def __init__(self,parent=None):
        super().__init__(parent)
        self.port=None
        self.poll=QTimer(self)
        self.poll.setInterval(200)
        self.poll.timeout.connect(self.tick)
        self.clear()

    def clear(self):
        self.state='Офлайн'
        self.buffer=bytearray()
        self.version=''
        self.settings={}
        self.modal=''
        self.pins=''
        self.xyz=self.wco=None
        self.feed='—'
        self.accessories=''
        self.overrides=['—']*3
        self.contact=None
        self.last=time.monotonic()
        self.reset_batch()

    def reset_batch(self):
        self.task=''
        self.pending=''
        self.pulse_replies=[]
        self.source=None
        self.paused=False
        self.drain=False
        self.sent=0
        self.cancelled=False

    @property
    def ready(self):
        return bool(self.port and self.version and not self.paused and not self.task and self.state=='Idle'
                    and time.monotonic()-self.last<1.5)

    @property
    def work(self):
        if self.xyz is not None and self.wco is not None:
            return tuple(a-b for a,b in zip(self.xyz,self.wco))

    def connect_port(self,name,baud):
        if not QSerialPort:
            raise ValueError('Установите python3-pyqt5.qtserialport для работы с UART.')
        if not name or self.port:
            raise ValueError('Выберите свободный последовательный порт.')
        port=QSerialPort(self)
        port.setPortName(name)
        port.setBaudRate(baud)
        if not port.open(QIODevice.ReadWrite):
            port.deleteLater()
            raise ValueError(port.errorString())
        self.clear()
        self.port=port
        port.readyRead.connect(self.receive)
        port.errorOccurred.connect(self.serial_error)
        self.state='Ожидание GRBL'
        self.poll.start()
        self.changed.emit()
        self.write(b'?')

    def serial_error(self,err):
        if self.port and err in (QSerialPort.ResourceError,QSerialPort.ReadError,QSerialPort.WriteError):
            self.disconnect_port('Нет связи. Проверьте станок вручную. '+self.port.errorString())

    def disconnect_port(self,reason='Порт закрыт'):
        self.poll.stop()
        port,self.port=self.port,None
        if port:
            port.close()
            port.deleteLater()
        self.finish(False)
        self.clear()
        self.invalidated.emit()
        self.message.emit(reason)
        self.changed.emit()

    def write(self,data):
        if self.port and self.port.write(data)!=len(data):
            self.disconnect_port('Ошибка UART. Проверьте состояние станка.')

    def tick(self):
        if self.task=='Прицел' and time.monotonic()-self.started>2.5:
            self.fault('Нет подтверждения отключения лазера. Проверьте станок.')
        elif self.task=='Связь' and time.monotonic()-self.started>6:
            self.disconnect_port('Нет ответа на запрос версии или параметров GRBL.')
        elif time.monotonic()-self.last>5:
            if self.version:
                self.write(b'!\x85')
                if self.port:self.port.flush()
            self.disconnect_port('Нет статуса GRBL более 5 с. Остановка не подтверждена!')
        else:
            self.write(b'?')

    def receive(self):
        if not self.port:
            return
        self.buffer.extend(bytes(self.port.readAll()))
        while self.port and b'\n' in self.buffer:
            row,_,self.buffer=self.buffer.partition(b'\n')
            try:
                self.line(row.decode('ascii',errors='replace').strip())
            except (ValueError,OverflowError) as e:
                self.fault(str(e))
        if len(self.buffer)>8192:
            self.disconnect_port('Неизвестный ответ UART. Проверьте скорость.')

    def finish(self,success):
        task=self.task
        self.reset_batch()
        if task:
            self.finished.emit(task,success)
        self.changed.emit()

    def reset(self):
        self.finish(False)
        self.invalidated.emit()
        self.clear()
        self.state='Сброс'
        self.write(b'\x18')
        self.changed.emit()

    def fault(self,text):
        self.message.emit('ОШИБКА  ›  '+text)
        if self.task=='Связь':
            self.disconnect_port('Нет подтверждения GRBL 1.1. '+text)
        elif self.task=='Настройки':
            self.settings.clear()
            self.finish(False)
            self.message.emit('Настройки записаны не полностью. Прочитайте $$ повторно.')
        elif self.task in ('УП','Карта','Щуп','Обход','Макрос','Шпиндель','Прицел'):
            self.reset()
        else:
            self.finish(False)

    @property
    def beam_ready(self):
        return self.ready and self.beam_compatible

    @property
    def beam_compatible(self):
        return (self.settings.get(32)==1 and self.settings.get(31)==0
                and self.settings.get(30,0)>=100 and self.overrides[-1:]==['100']
                and not set('SC').intersection(self.accessories) and 'D' not in self.pins)

    def aim(self):
        if not self.beam_ready:raise ValueError('Проверьте режим лазера и диапазон S.')
        self.start('Прицел',['M5S0'])

    def start(self,name,commands):
        if not self.port or self.task or self.paused or self.state not in ('Idle','Alarm'):
            raise ValueError('Контроллер занят или недоступен.')
        if name!='Связь' and not self.version:
            raise ValueError('Нет подтверждения версии GRBL 1.1.')
        if self.state=='Alarm' and name not in ('Связь','Чтение','Разблокировка','База'):
            raise ValueError('GRBL в состоянии Alarm.')
        self.task=name
        self.source=iter(commands)
        self.started=time.monotonic()
        self.changed.emit()
        self.next_line()

    def next_line(self):
        if self.paused or self.pending or not self.source:
            return
        try:
            for raw in self.source:
                line=command(raw)
                if line:
                    self.pending=line
                    if 'G38.' in line:
                        self.contact=None
                    if self.task!='УП':
                        self.message.emit('→  '+line)
                    self.write((line+'\n').encode('ascii'))
                    return
            self.source=None
            self.drain=True
            self.write(b'?')
        except ValueError as exc:
            self.fault(str(exc))

    def jog(self,delta,feed):
        if self.task=='JOG':
            if self.pending or self.cancelled or self.state not in ('Idle','Jog'):
                return
            self.drain=False
        elif self.ready:
            self.task='JOG'
        else:
            return
        self.pending='$J=G91G21'+''.join(f'{axis}{v:.5f}' for axis,v in zip('XYZ',delta) if v)+f'F{feed}'
        self.write((self.pending+'\n').encode())
        self.changed.emit()

    def cancel_jog(self):
        if self.task=='JOG' or self.state=='Jog':
            self.cancelled=True
            self.write(b'\x85')

    def hold(self):
        if self.task=='Прицел':
            self.reset()
            return
        if self.task=='JOG' or self.state=='Jog':
            self.cancel_jog()
        elif self.port and (self.task or self.state=='Run'):
            self.paused=True
            self.write(b'!')
            self.changed.emit()

    def resume(self):
        if self.state not in ('Hold:0','Idle','Door:0') or not self.port:
            return
        self.paused=False
        self.write(b'~')
        self.next_line()

    def line(self,text):
        if not text:
            return
        if text.startswith('<') and text.endswith('>'):
            self.status(text[1:-1].split('|'))
            return
        if text=='ok':
            if not self.pending:
                return
            if 'G38.' in self.pending and self.contact is None:
                self.fault('Нет подтверждённого касания щупа.')
                return
            if self.pending.startswith(('G10','G21G10','$13=','$H')):
                self.wco=None
                self.invalidated.emit()
            if self.task=='Прицел':
                if self.pending=='M5S0' and self.sent==0:
                    if (self.state!='Idle' or self.paused or not self.beam_compatible
                            or time.monotonic()-self.started>.75):
                        self.fault('Прицел отменён. Проверьте состояние GRBL.')
                        return
                    # Queue shutoff alongside the pulse instead of waiting for a host timer.
                    burst=['G1M3S1F100','G4P1','M5S0','G0']
                    self.sent=1
                    self.pending=burst[0]
                    self.pulse_replies=burst[1:]
                    self.message.emit('→  '+'  ·  '.join(burst))
                    self.write(('\n'.join(burst)+'\n').encode('ascii'))
                    return
                if self.pulse_replies:
                    self.pending=self.pulse_replies.pop(0)
                    return
            self.pending=''
            self.sent+=1
            if self.task=='УП':
                self.accepted.emit(self.sent)
            if self.task=='JOG':
                self.drain=True
            else:
                self.next_line()
            return
        if text.startswith('error:'):
            self.fault(text+'   '+self.pending)
            return
        self.message.emit('←  '+text)
        if text.startswith('Grbl '):
            self.finish(False)
            self.clear()
            self.invalidated.emit()
            self.state='Инициализация'
            self.changed.emit()
        elif text.startswith('ALARM:'):
            self.state='Alarm'
            self.invalidated.emit()
            self.finish(False)
        elif text.startswith('[VER:1.1'):
            self.version=text[5:].split(':')[0]
        elif text.startswith('[GC:'):
            self.modal=text[4:-1]
        elif text.startswith('[PRB:') and 'G38.' in self.pending:
            xyz,success=text[5:-1].split(':')
            self.contact=triple(xyz) if success=='1' else None
        elif re.fullmatch(r'\$\d+=[+-]?[0-9.]+',text):
            k,v=text[1:].split('=')
            value=float(v)
            if not math.isfinite(value):
                raise ValueError('Недопустимый параметр GRBL')
            self.settings[int(k)]=value

    def status(self,fields):
        self.last=time.monotonic()
        self.state=fields[0]
        if self.state=='Alarm' and self.task not in ('','База','Разблокировка','Связь','Чтение'):
            self.invalidated.emit()
            self.finish(False)
            return
        data=dict(item.split(':',1) for item in fields[1:] if ':' in item)
        self.pins=data.get('Pn','')
        self.feed=data.get('FS',data.get('F','—'))
        if 'Ov' in data:
            self.overrides=data['Ov'].split(',')
            self.accessories=data.get('A','')
        if 'WCO' in data:
            wco=triple(data['WCO'])
            if self.wco is not None and self.wco!=wco:
                self.invalidated.emit()
            self.wco=wco
        if 'MPos' in data:
            self.xyz=triple(data['MPos'])
        elif 'WPos' in data and self.wco is not None:
            self.xyz=tuple(x+y for x,y in zip(triple(data['WPos']),self.wco))
        if self.state.startswith(('Hold','Door')):
            self.paused=True
        elif self.state=='Idle' and not self.task:
            self.paused=False
        if self.drain and not self.pending and self.state in ('Idle','Alarm'):
            if self.task=='Связь' and not self.version:
                self.disconnect_port('Не удалось подтвердить GRBL 1.1.')
                return
            self.finish(self.state=='Idle' or self.task in ('Связь','Чтение'))
        elif self.port and not self.task and not self.version and self.state in ('Idle','Alarm'):
            self.start('Связь',['$I','$$','$G'])
        self.changed.emit()
