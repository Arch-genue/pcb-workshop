"""Actions for the separate GRBL window. Preview never owns a serial port."""
import math
import re
import time
from PyQt5.QtCore import Qt, QTimer, QEvent, QSettings, QPointF
from PyQt5.QtWidgets import (QApplication,QDialog,QDialogButtonBox,QDoubleSpinBox,QFormLayout,
    QMessageBox,QCheckBox,QPlainTextEdit,QLineEdit,QComboBox,QAbstractSpinBox,QSlider,
    QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,QHeaderView,QPushButton)
from grbl import Controller,command
from machine_jobs import probe_z,outline,prepare,HeightMap


DIRECTIONS={Qt.Key_Left:(-1,0,0),Qt.Key_Right:(1,0,0),Qt.Key_Up:(0,1,0),
            Qt.Key_Down:(0,-1,0),Qt.Key_PageUp:(0,0,1),Qt.Key_PageDown:(0,0,-1)}
PARAMS={0:'Импульс шага, мкс',1:'Задержка выключения, мс',2:'Инверсия STEP',3:'Инверсия DIR',
        4:'Инверсия разрешения',5:'Инверсия концевиков',6:'Инверсия щупа',10:'Маска статуса',
        11:'Сопряжение, мм',12:'Допуск дуг, мм',13:'Отчёты в дюймах',20:'Программные пределы',
        21:'Аппаратные пределы',22:'Поиск базы',23:'Направление базирования',24:'Подача поиска',
        25:'Скорость подхода',26:'Подавление дребезга',27:'Отход от концевика',
        30:'Максимум S',31:'Минимум S',32:'Лазерный режим'}
for base,title in [(100,'Шагов/мм'),(110,'Скорость, мм/мин'),(120,'Ускорение, мм/с²'),(130,'Ход, мм')]:
    for k,axis in enumerate('XYZ'):
        PARAMS[base+k]=axis+' • '+title


def confirm(parent,title,text):
    return QMessageBox.question(parent,title,text,QMessageBox.Yes|QMessageBox.No,
                                QMessageBox.No)==QMessageBox.Yes


def decimal(value,low,high):
    field=QDoubleSpinBox()
    field.setDecimals(3)
    field.setRange(low,high)
    field.setValue(value)
    field.setSuffix(' мм')
    return field


class Controls:
    def init_controller(self):
        self.c=Controller(self)
        self.prefs=QSettings('PCBWorkshop','Machine')
        self.surface=None
        self.held=None
        self.manual_power=False
        self.jog_clock=QTimer(self)
        self.jog_clock.setInterval(85)
        self.jog_clock.timeout.connect(self.jog_tick)
        self.active_lines=[]
        self.last_progress=0
        self.c.message.connect(self.report)
        self.c.changed.connect(self.sync)
        self.c.finished.connect(self.finished)
        self.c.invalidated.connect(self.drop_map)
        self.c.accepted.connect(self.progress)
        self.continuous.toggled.connect(self.release_jog)
        self.keys.toggled.connect(self.release_jog)
        self.plan.height_map=None
        self.status_label.setMinimumWidth(84)
        self.port.setCurrentText(self.prefs.value('port',self.port.currentText()))
        self.baud.setCurrentText(self.prefs.value('baud','115200'))
        self.macros.addItems(sorted(self.macro_data()))
        QApplication.instance().installEventFilter(self)
        self.sync()

    def report(self,message):
        self.log.appendPlainText(message)
        if message.startswith(('ОШИБКА','←  ALARM:','Нет связи','Нет статуса','Ошибка UART','Нет подтверждения')):
            self.page(0)

    def sync(self):
        c=self.c
        online=bool(c.port)
        busy=bool(c.task) or (online and c.state not in ('Idle','Alarm'))
        self.connection.setText('Отключить' if online else 'Подключить')
        for widget in (self.port,self.baud,self.refresh_ports):
            widget.setEnabled(not online)
        self.status_label.setText('●  '+c.state)
        self.coord_label.setText(('G54' if 'G54' in c.modal.split() else 'GRBL')+' · мм' if online else 'Модель · мм')
        self.status_text.setText(('  •  '+(c.task or 'Связь')+'   /   F,S  '+c.feed+
                                  '   /   Входы  '+(' '.join(c.pins) or '—')+'   /   '+(c.accessories or '—'))
                                 if online else '  •  Автономный просмотр   /   UART отключён')
        self.hint.setText('Esc  Пауза / отмена JOG' if online else 'XY  ← ↑ ↓ →     Z  PgUp / PgDn     Esc  Стоп')
        self.setWindowTitle('PCB Workshop   /   Станок GRBL 1.1   ·   '+c.state)
        self.open_btn.setEnabled(not busy)
        for mode in self.modes:
            mode.setEnabled(not busy and not self.held)
        self.play.setEnabled(not busy and not self.timer.isActive())
        self.position.setEnabled(not online)
        self.speed_box.setVisible(not online)
        self.jog_box.setEnabled(not online or c.ready or c.task=='JOG')
        self.pause_btn.setEnabled(not online or bool(c.task) or c.state.startswith(('Hold','Run','Door')))
        self.status_label.setStyleSheet('background:#532939;color:#ff9b9b' if c.state=='Alarm' else
                                       'background:#234c45;color:#82f5ce' if c.ready else '')
        matching=c.settings.get(32)==int(self.laser)
        self.start_btn.setEnabled(c.ready and not self.sample and not self.load_failed)
        if not online:self.lit_frame.setChecked(False)
        self.lit_frame.setEnabled(online and not busy and (c.beam_ready or self.lit_frame.isChecked()))
        self.aim_btn.setEnabled(self.laser and c.beam_ready and not self.held)
        self.outline_btn.setEnabled(c.ready and not self.sample and not self.load_failed
                                    and (not self.lit_frame.isChecked() or c.beam_ready))
        self.pause_btn.setText('▶ Продолжить' if c.paused else 'Ⅱ  Пауза')
        self.probe_btn.setEnabled(c.ready and not self.laser)
        self.scan.setEnabled(c.ready and not self.laser and not self.sample and not self.load_failed)
        for w in (self.nx,self.ny,self.probe_speed):
            w.setEnabled(not busy)
        self.compensate.setEnabled(bool(c.ready and self.surface and self.surface.complete and not self.laser))
        self.send_mdi.setEnabled(c.ready)
        self.mdi.setPlaceholderText('Команда MDI  ·  Enter для проверки' if online else 'Черновик команды MDI   ·   без отправки')
        self.home_btn.setEnabled(online and bool(c.version) and not busy)
        self.unlock.setEnabled(online and c.state=='Alarm' and not c.task)
        self.enable.setEnabled(c.ready and not self.laser and c.settings.get(32)==0)
        self.off.setEnabled(c.ready)
        self.reset_btn.setEnabled(online)
        self.read_settings.setEnabled(online and not busy and bool(c.version))
        self.edit_settings.setEnabled(c.ready and bool(c.settings))
        self.run_macro.setEnabled(c.ready and bool(self.macros.count()))
        self.adjust.setEnabled(online and bool(c.version) and c.task not in ('Прицел','Обход'))
        self.feedback.setText('Подача / быстрый ход / S     '+'  ·  '.join(v+'%' for v in c.overrides))
        self.inputs.setText('   '.join(('● ' if a in c.pins else '○ ')+b
                                         for a,b in zip('XYZPD',['X','Y','Z','Щуп','Дверь'])))
        self.mode_info.setText('    '.join(f'${n} = {c.settings.get(n,"—")}' for n in (13,30,31,32)))
        if online:
            maximum=int(c.settings.get(30,0))
            self.power.setMaximum(max(0,min(maximum,10000000)))
            self.output.setText(f'GRBL  {c.version}    $32 = {c.settings.get(32,"—")}    S max {maximum}'
                                if matching else 'Проверьте $32 во вкладке GRBL')
            self.output.setStyleSheet('' if matching else 'color:#ffb472')
            if c.work is not None and c.settings.get(13)==0:
                self.xyz=list(c.xyz)
                self.offset=list(c.wco)
                self.update_position()
                self.plan.z=c.work[2]
            else:
                for box in self.work+self.absolute:
                    box.setText('—')
                if c.settings.get(13)==1:
                    self.coord_label.setText('Нужен $13=0')
        else:
            self.output.setText('Автономный просмотр')
            self.output.setStyleSheet('')
        if self.laser and c.ready and not c.beam_ready:
            self.output.setText('Проверьте $30–32 и коррекцию S')
        if self.surface:
            self.plan.height_map=self.surface
            self.map_info.setText(f'Промерено {len(self.surface.values)} из {self.surface.nx*self.surface.ny}')
            self.plan.update()

    def finished(self,name,ok):
        if ok and name=='Шпиндель':
            self.manual_power=True
        if ok and name in ('Выключить','УП','Обход','Щуп','Карта'):
            self.manual_power=False
        if name=='JOG':
            if not ok:
                self.release_jog()
            return
        self.log.appendPlainText(name+('  •  Готово' if ok else '  •  Прервано'))
        if name=='Карта' and not ok:
            self.drop_map()
        if name=='Связь' and ok:
            self.prefs.setValue('port',self.port.currentText())
            self.prefs.setValue('baud',self.baud.currentText())
        if name=='УП':
            self.active_lines=[]
        if name in ('Щуп','Ноль','База','Настройки','MDI','Макрос'):
            self.drop_map()

    def drop_map(self):
        self.surface=None
        self.plan.height_map=None
        self.compensate.setChecked(False)
        self.compensate.setEnabled(False)
        self.map_info.setText('Карты нет. Промер по границам УП.')
        self.plan.update()

    def connect_uart(self):
        self.release_jog()
        self.pause()
        if self.c.port:
            if (self.c.task or self.c.state not in ('Idle','Alarm') or self.manual_power
                    or set('SC') & set(self.c.accessories)):
                if not confirm(self,'Отключить UART?','Будет отправлен сброс. Отключение не гарантирует остановку.'):
                    return
                self.c.reset()
                if self.c.port:
                    self.c.port.flush()
            self.c.disconnect_port()
            self.offset=[0.,0.,0.]
            self.stop()
            self.keys.setChecked(False)
            return
        self.keys.setChecked(False)
        self.manual_power=False
        self.power.setValue(0)
        try:
            self.c.connect_port(self.port.currentText().strip(),int(self.baud.currentText()))
        except ValueError as exc:
            self.problem(exc)

    def problem(self,exc):
        self.page(0)
        self.log.appendPlainText('⚠  '+str(exc))

    def submit(self,name,lines,question=None,mode=False):
        if question and not confirm(self,name,question):
            return False
        c=self.c
        try:
            if self.held or time.monotonic()-c.last>1.5:
                raise ValueError('Остановите JOG и дождитесь статуса контроллера.')
            if mode and c.settings.get(32)!=int(self.laser):
                raise ValueError('Режим окна не совпадает с $32. Проверьте модуль и настройки GRBL.')
            if name in ('УП','Щуп','Карта','Обход','Ноль') and (c.work is None or
                    c.settings.get(13)!=0 or 'G54' not in c.modal.split()):
                raise ValueError('Требуются G54, $13=0 и полученное смещение WCO.')
            if name in ('Щуп','Карта') and 'P' in c.pins:
                raise ValueError('Щуп уже активен. Проверьте подключение и полярность.')
            c.start(name,lines)
            return True
        except ValueError as exc:
            self.problem(exc)
            return False

    def start_job(self):
        if not self.c.ready or self.sample or self.load_failed:
            return
        try:
            surface=self.surface if self.compensate.isChecked() else None
            if surface and surface.wco!=self.c.wco:
                raise ValueError('После смены нуля нужен новый промер.')
            sequence=prepare(self.lines,self.moves,self.laser,self.c.settings.get(30,0),surface)
        except ValueError as exc:
            self.problem(exc)
            return
        message=(self.name.text()+'\n'+self.extent.text()+'\n'+self.power_type.text()+
                 ('  •  С картой Z' if surface else '  •  Без компенсации')+
                 '\nПроверены модуль, ноль G54, крепление и свободный ход? Запустить УП?')
        if not confirm(self,'Пуск станка',message):
            return
        if surface and surface is not self.surface:
            self.problem('Карта утратила привязку.')
            return
        self.active_lines=sequence
        if not self.submit('УП',(line for _,line in sequence),mode=True):
            self.active_lines=[]

    def progress(self,n):
        if n>len(self.active_lines):
            return
        now=time.monotonic()
        if n!=len(self.active_lines) and now-self.last_progress<.1:
            return
        self.last_progress=now
        line,code=self.active_lines[n-1]
        self.count.setText(f'Принято  {line} / {len(self.lines)}')
        self.frame.setText(code)
        self.percent.setText(f'{n/len(self.active_lines):.0%}')
        self.position.blockSignals(True)
        self.position.setValue(round(self.position.maximum()*n/len(self.active_lines)))
        self.position.blockSignals(False)
        if line and self.pages.currentWidget()==self.code:
            self.highlight(line)

    def pause_job(self):
        if not self.c.port:
            self.pause()
        elif self.c.paused:
            if confirm(self,'Продолжить','Возобновить движение?'):
                self.c.resume()
        else:
            self.c.hold()

    def stop_job(self):
        self.release_jog()
        if self.c.port:
            self.manual_power=False
            self.c.reset()
        else:
            self.stop()

    def zero_controller(self,axes):
        letters=''.join('XYZ'[i]+'0' for i in axes)
        self.submit('Ноль',['G21G10L20P1'+letters,'$G'],f'Записать ноль {letters} в G54 в текущей позиции?')

    def frame_label(self):
        self.outline_btn.setText('Обход · S1' if self.lit_frame.isChecked() else 'Обход')
        if hasattr(self,'c'):self.sync()

    def aim_laser(self):
        if not self.laser or not self.c.beam_ready or self.held:return
        if not confirm(self,'Прицел лазера',
                'Включить неподвижный луч M3 S1 на 1 секунду? Даже S1 может быть опасен. '
                'Проверьте защиту глаз и рабочей зоны.'):return
        if self.laser and not self.held:
            try:self.c.aim()
            except ValueError as exc:self.problem(exc)

    def frame_job(self):
        if self.sample or self.load_failed or not self.c.ready:return
        lit=self.laser and self.lit_frame.isChecked()
        feed=self.feed.value()
        try:lines=outline(self.plan.bounds,feed,lit)
        except ValueError as exc:
            self.problem(exc)
            return
        text=('Подъезд без луча. Обход с лазером M4 S1. Проверьте защиту глаз и рабочей зоны.'
              if lit else 'Обход с выключенным инструментом M5.')
        if not confirm(self,'Обход',f'{text}\nF{feed} на текущей высоте Z. Проверьте свободный ход.\n'+self.extent.text()):return
        if lit and not (self.laser and self.c.beam_ready):return
        self.submit('Обход',lines,mode=True)

    def probe_dialog(self,mapping):
        c=self.c
        if not c.ready or self.laser or c.work is None:
            self.problem('Нужен режим фрезера и координаты GRBL.')
            return
        dlg=QDialog(self)
        dlg.setWindowTitle('Карта высот' if mapping else 'Поиск нуля Z')
        form=QFormLayout(dlg)
        form.addRow(QLabel('Проверьте вход P касанием и размыканием. Шпиндель должен быть остановлен.'))
        status=QLabel()
        form.addRow(status)
        def pin():
            status.setText('P  ●  Контакт' if 'P' in c.pins else 'P  ○  Разомкнут')
        pin()
        c.changed.connect(pin)
        depth=decimal(5,.01,50)
        retract=decimal(2,.1,10)
        plate=decimal(0,0,20)
        form.addRow('Предел поиска вниз от текущего Z',depth)
        form.addRow('Толщина пластины',plate)
        if mapping:
            form.addRow(QLabel(f'Переезды по сетке на текущей высоте Z {c.work[2]:.3f} мм.\n'+self.extent.text()))
        else:
            form.addRow('Подъём после касания',retract)
        form.addRow('Подача, мм/мин',QLabel(str(self.probe_speed.value())))
        check=QCheckBox('Щуп подключён, контакт проверен, перемещения свободны')
        form.addRow(check)
        actions=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        actions.accepted.connect(dlg.accept)
        actions.rejected.connect(dlg.reject)
        actions.button(QDialogButtonBox.Ok).setEnabled(False)
        check.toggled.connect(actions.button(QDialogButtonBox.Ok).setEnabled)
        form.addRow(actions)
        accepted=dlg.exec_()
        c.changed.disconnect(pin)
        if not accepted or not check.isChecked() or not c.ready or c.work is None:
            return
        args=(c,depth.value(),self.probe_speed.value(),plate.value())
        self.drop_map()
        if mapping:
            try:
                self.surface=HeightMap(self.plan.bounds,self.nx.value(),self.ny.value(),c.wco)
            except ValueError as exc:
                self.problem(exc)
                return
            if not self.submit('Карта',self.surface.measure(*args),mode=True):
                self.drop_map()
        else:
            self.submit('Щуп',probe_z(*args,retract.value()),mode=True)

    def jog_down(self,direction,key=None):
        if self.held:
            return
        if not self.continuous.isChecked():
            self.jog(*direction)
            return
        if self.c.port and not self.c.ready:
            return
        self.held=(direction,key)
        self.jog_clock.start()
        self.jog_tick()

    def jog_tick(self):
        if not self.held:
            return
        if self.c.port and (time.monotonic()-self.c.last>.65 or self.c.state not in ('Idle','Jog')):
            self.release_jog()
            return
        d=self.held[0]
        self.jog(*d,distance=self.feed.value()*.085/60/math.hypot(*d))

    def release_jog(self,*args):
        self.jog_clock.stop()
        if self.held:
            self.held=None
            self.c.cancel_jog()
            self.sync()

    def eventFilter(self,obj,event):
        if not hasattr(self,'held'):
            return False
        kind=event.type()
        if kind in (QEvent.ApplicationDeactivate,QEvent.WindowDeactivate,QEvent.FocusOut) and self.held:
            self.release_jog()
        if kind==QEvent.KeyRelease and self.held and event.key()==self.held[1] and not event.isAutoRepeat():
            self.release_jog()
            return True
        if kind==QEvent.KeyPress and self.isActiveWindow() and not QApplication.activeModalWidget():
            if event.key()==Qt.Key_Escape:
                if not event.isAutoRepeat():
                    self.release_jog()
                    if self.c.port:
                        self.c.hold()
                    else:
                        self.stop()
                return True
            if (self.keys.isChecked() and event.key() in DIRECTIONS and not event.modifiers()
                    and not isinstance(self.focusWidget(),(QLineEdit,QComboBox,QAbstractSpinBox,QPlainTextEdit,QSlider))):
                if not event.isAutoRepeat():
                    self.jog_down(DIRECTIONS[event.key()],event.key())
                return True
        return False

    def closeEvent(self,event):
        self.release_jog()
        if self.c.port:
            self.connect_uart()
        if self.c.port:
            event.ignore()
            return
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)

    def macro_data(self):
        return self.prefs.value('macros',{}) or {}

    def edit_macro(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('Макросы MDI')
        form=QFormLayout(dlg)
        data=self.macro_data()
        name=QLineEdit(self.macros.currentText())
        code=QPlainTextEdit(data.get(name.text(),''))
        form.addRow('Имя',name)
        form.addRow('По одной команде на строку',code)
        form.addRow(QLabel('Новое имя создаст копию. Пустой текст удалит макрос.'))
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        form.addRow(buttons)
        if dlg.exec_() and name.text().strip():
            key=name.text().strip()
            if code.toPlainText().strip():
                data[key]=code.toPlainText().strip()
            else:
                data.pop(key,None)
            self.prefs.setValue('macros',data)
            self.macros.clear()
            self.macros.addItems(sorted(data))
            self.macros.setCurrentText(key)
            self.sync()

    def manual(self,macro=False):
        if not self.c.port:
            self.draft()
            return
        raw=self.macro_data().get(self.macros.currentText(),'') if macro else self.mdi.text()
        try:
            lines=[command(line) for line in raw.splitlines() if line.strip()]
            if not lines or not all(lines):
                raise ValueError('Пустая команда.')
            if any('$' in s and s not in ('$G','$$','$#','$I','$N','$') for s in lines):
                raise ValueError('Для системных команд используйте кнопки станка и настройки GRBL.')
            if any(re.search(r'G0*38\.',s) for s in lines):
                raise ValueError('Используйте кнопку «Щуп Z» с подтверждением.')
            driven=any(re.search(r'M0*[34](?![0-9])',s) for s in lines)
            if self.laser and driven:
                raise ValueError('Для включения лазера загрузите УП.')
            if self.submit('Макрос' if macro else 'MDI',lines+['$G'],'Выполнить на станке?\n'+'\n'.join(lines),driven):
                if driven:self.manual_power=True
                if not macro:
                    self.mdi.clear()
        except ValueError as exc:
            self.problem(exc)

    def settings_dialog(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('GRBL 1.1 • Настройки контроллера')
        dlg.resize(510,600)
        col=QVBoxLayout(dlg)
        original=dict(self.c.settings)
        table=QTableWidget(len(original),3)
        table.setHorizontalHeaderLabels(['Код','Назначение','Значение'])
        table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        table.verticalHeader().hide()
        for i,k in enumerate(sorted(original)):
            for j,text in enumerate((f'${k}',PARAMS.get(k,'Параметр'),f'{original[k]:.10g}')):
                item=QTableWidgetItem(text)
                if j!=2:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                table.setItem(i,j,item)
        col.addWidget(table)
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        col.addWidget(buttons)
        if not dlg.exec_():
            return
        changed=[]
        for i,k in enumerate(sorted(original)):
            value=table.item(i,2).text().strip().replace(',','.')
            if not re.fullmatch(r'\d{1,9}(?:\.\d{1,8})?',value):
                self.problem(f'Проверьте значение ${k}.')
                return
            if float(value)!=original[k]:
                changed.append(f'${k}={value}')
        if changed:
            self.submit('Настройки',changed+['$$','$G'],'Записать в EEPROM?\n'+'\n'.join(changed))

    def overrides(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('Коррекции в реальном времени')
        form=QFormLayout(dlg)
        for title,items in [
                ('Подача',['−10%','−1%','100%','+1%','+10%']),
                ('Шпиндель / S',['−10%','−1%','100%','+1%','+10%']),
                ('Быстрый ход',['25%','50%','100%'])]:
            from PyQt5.QtWidgets import QHBoxLayout
            row=QHBoxLayout()
            codes=([0x97,0x96,0x95] if len(items)==3 else
                   [n+(9 if title.startswith('Ш') else 0) for n in [0x92,0x94,0x90,0x93,0x91]])
            for text,code in zip(items,codes):
                b=QPushButton(text)
                b.setAutoDefault(False)
                b.clicked.connect(lambda _,key=code:self.c.write(bytes([key])))
                row.addWidget(b)
            form.addRow(title,row)
        actual=QLabel(self.feedback.text())
        def refresh():
            if not self.c.port:
                dlg.close()
            else:
                actual.setText(self.feedback.text())
        self.c.changed.connect(refresh)
        dlg.finished.connect(lambda _:self.c.changed.disconnect(refresh))
        form.addRow(actual)
        form.addRow(QLabel('Изменения применяются сразу.'))
        hold=QPushButton('Пауза')
        hold.clicked.connect(self.c.hold)
        form.addRow(hold)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.show()

    def spindle(self):
        value=self.power.value()
        if not self.laser and value:
            self.submit('Шпиндель',[f'M3S{value}'],'Включить шпиндель с S'+str(value)+'?',True)

    def preview_connected(self):
        from machine_view import Plan
        dlg=QDialog(self)
        dlg.setWindowTitle('Предпросмотр  /  '+self.name.text())
        dlg.resize(950,620)
        col=QVBoxLayout(dlg)
        plan=Plan()
        plan.laser=self.laser
        plan.rapid=self.plan.rapid
        plan.load(self.moves,self.lines)
        plan.set_3d(self.plan.three)
        col.addWidget(plan)
        three=QCheckBox('3D')
        three.setChecked(plan.three)
        three.toggled.connect(plan.set_3d)
        col.addWidget(three)
        text=QLabel()
        text.setTextFormat(Qt.PlainText)
        col.addWidget(text)
        slider=QSlider(Qt.Horizontal)
        slider.setRange(1,len(self.moves))
        def seek(i):
            n,_,_,point=self.moves[i-1]
            plan.tool=QPointF(*point[:2])
            plan.z=point[2]
            text.setText(f'{n}   {self.lines[n-1]}')
            plan.update()
        slider.valueChanged.connect(seek)
        col.addWidget(slider)
        seek(1)
        dlg.exec_()
