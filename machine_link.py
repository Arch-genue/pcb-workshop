"""Launch the independent station. No files are left in the project directory."""
import subprocess
import sys
import threading
from pathlib import Path

from PyQt5.QtWidgets import QMessageBox


def _send(process, data):
    try:
        process.communicate(data)
    except BrokenPipeError:
        process.wait()


def launch(parent, data=None, filename='', laser=False):
    entry = getattr(__loader__, 'archive', None) or Path(__file__).with_name('main.py')
    args = [sys.executable, str(entry), '--machine']
    if laser:
        args.append('--laser')
    if data is not None:
        args.extend(['--stdin', Path(filename).name])
    try:
        child = subprocess.Popen(args, start_new_session=True,
                                 stdin=subprocess.PIPE if data is not None else subprocess.DEVNULL)
    except OSError as exc:
        QMessageBox.warning(parent, 'Станок', str(exc))
        return
    threading.Thread(target=_send, args=(child, data), daemon=True).start()


def station(args, factory):
    """Reuse an existing station. Local IPC supports opening only, never execution."""
    import json
    from PyQt5.QtCore import QStandardPaths, QLockFile, QTimer, Qt
    from PyQt5.QtNetwork import QLocalServer, QLocalSocket
    from machine_view import MAX_BYTES

    data=b''
    name=''
    laser='--laser' in args
    if '--stdin' in args:
        name=args[-1]
        data=sys.stdin.buffer.read(MAX_BYTES+1)
    else:
        paths=[arg for arg in args if not arg.startswith('--')]
        if paths:
            name=Path(paths[0]).name
            try:
                with open(paths[0],'rb') as f:
                    data=f.read(MAX_BYTES+1)
            except OSError as exc:
                QMessageBox.warning(None,'Ошибка чтения',str(exc))
                return None
    if len(data)>MAX_BYTES:
        QMessageBox.warning(None,'УП','Файл больше 16 МиБ.')
        return None
    address=QStandardPaths.writableLocation(QStandardPaths.RuntimeLocation)+'/pcb-workshop-grbl'
    lock=QLockFile(address+'.lock')
    lock.setStaleLockTime(0)
    if not lock.tryLock():
        socket=QLocalSocket()
        socket.connectToServer(address)
        if socket.waitForConnected(1500):
            header=json.dumps([len(data),name,laser]).encode()+b'\n'
            socket.write(header+data)
            while socket.bytesToWrite() and socket.waitForBytesWritten(3000):
                pass
            if socket.bytesAvailable() or socket.waitForReadyRead(6000):
                if bytes(socket.readAll())==b'ok':
                    return None
        QMessageBox.warning(None,'Станок','УП не передана. Проверьте уже открытое окно станка.')
        return None

    w=factory(laser)
    w.station_lock=lock
    server=w.server=QLocalServer(w)
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(address)
    if not server.listen(address):
        QMessageBox.warning(w,'Станок',server.errorString())
        return None

    def request():
        sock=server.nextPendingConnection()
        packet=bytearray()
        def receive():
            packet.extend(bytes(sock.readAll()))
            if len(packet)>MAX_BYTES+4096:
                sock.abort()
                return
            head,sep,body=packet.partition(b'\n')
            if not sep:
                return
            try:
                length,title,mode=json.loads(head)
                if type(length)!=int or not isinstance(title,str) or type(mode)!=bool:
                    raise ValueError()
            except (TypeError,ValueError):
                sock.abort()
                return
            if len(body)<length:
                return
            sock.readyRead.disconnect(receive)
            from PyQt5.QtWidgets import QApplication
            available=not (w.held or w.c.task or QApplication.activeModalWidget()
                           or (w.c.port and not w.c.ready))
            if title and available:
                available=w.load(bytes(body),Path(title).name,requested=mode)
            if w.isMinimized():
                w.setWindowState(w.windowState() & ~Qt.WindowMinimized)
            w.raise_()
            w.activateWindow()
            sock.write(b'ok' if available or not title else b'busy')
            sock.disconnectFromServer()
        sock.disconnected.connect(sock.deleteLater)
        sock.readyRead.connect(receive)
        QTimer.singleShot(12000,sock.abort)
        receive()

    server.newConnection.connect(request)
    if name:
        w.load(data,name)
    return w
