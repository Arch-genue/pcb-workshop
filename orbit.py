"""Shared orthographic camera for the machine preview and PCB viewer."""
import math
from PyQt5.QtCore import Qt,QPointF,pyqtSignal
from PyQt5.QtGui import QTransform,QPen,QColor
from PyQt5.QtWidgets import QWidget


class OrbitView(QWidget):
    cursorXY=pyqtSignal(float,float)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setMinimumSize(320,200)
        self.zoom=1.
        self.pan=QPointF()
        self.drag=None
        self.orbit=False
        self.three=True
        self.yaw=-.48
        self.pitch=.78

    def rotation_changed(self):
        pass

    def fit(self):
        self.zoom=1.
        self.pan=QPointF()
        self.update()

    def projection(self):
        c=self.bounds.center()
        a,b=math.cos(self.yaw),math.sin(self.yaw)
        u,v=math.sin(self.pitch),math.cos(self.pitch)
        def project(x,y,z):
            x-=c.x()
            y-=c.y()
            return QPointF(a*x-b*y,u*(b*x+a*y)+v*z)
        plane=QTransform(a,u*b,-b,u*a,0.,0.)
        plane.translate(-c.x(),-c.y())
        return plane,project

    def screen_transform(self,extent):
        scale=min((self.width()-108)/max(10,extent.width()),(self.height()-88)/max(10,extent.height()))*self.zoom
        t=QTransform().translate(self.width()/2+self.pan.x(),self.height()/2+self.pan.y())
        t.scale(scale,-scale).translate(-extent.center().x(),-extent.center().y())
        return t,scale

    def axes(self,p):
        a,b=math.cos(self.yaw),math.sin(self.yaw)
        u,v=math.sin(self.pitch),math.cos(self.pitch)
        p.save()
        p.resetTransform()
        origin=QPointF(62,self.height()-55)
        for name,pt,color in [('X',QPointF(a,-u*b),'#ff8591'),('Y',QPointF(-b,-u*a),'#7fe3aa'),('Z',QPointF(0,-v),'#80baff')]:
            p.setPen(QPen(QColor(color),2))
            p.drawLine(origin,origin+pt*34)
            p.drawText(origin+pt*47,name)
        p.restore()

    def mousePressEvent(self,event):
        self.orbit=self.three and event.button()==Qt.LeftButton
        self.drag=event.pos()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseReleaseEvent(self,event):
        self.drag=None
        self.setCursor(Qt.CrossCursor)

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            delta=event.pos()-self.drag
            if self.orbit:
                self.yaw+=delta.x()*.01
                self.pitch=max(-math.pi/2,min(math.pi/2,self.pitch+delta.y()*.01))
                self.rotation_changed()
            else:
                self.pan+=QPointF(delta)
            self.drag=event.pos()
            self.update()
        if self.three:return
        pt=self.matrix().inverted()[0].map(QPointF(event.pos()))
        self.cursorXY.emit(pt.x(),pt.y())

    def wheelEvent(self,event):
        pos=event.position()
        anchor=pos-QPointF(self.width()/2,self.height()/2)-self.pan
        old=self.zoom
        if not self.three:center=self.matrix().inverted()[0].map(pos)
        self.zoom=min(40,max(.2,self.zoom*1.2**(event.angleDelta().y()/120)))
        if self.three:self.pan+=anchor*(1-self.zoom/old)
        else:self.pan+=pos-self.matrix().map(center)
        self.update()

    def mouseDoubleClickEvent(self,event):
        self.fit()
