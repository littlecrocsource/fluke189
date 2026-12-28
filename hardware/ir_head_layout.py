import sys
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.lib.colors import HexColor as H, Color
MM=72/25.4; P=2.54; COLS,ROWS=7,11
W,L=(COLS+1)*P,(ROWS+1)*P
px=lambda c:c*P
py=lambda r:r*P
LEFT=['VDD','VDD','VREGIN','GPIO0','GPIO1','GPIO2','GPIO3','RSTb','CHREN','CHR1']
RIGHT=['GND','TXD','RXD','RTS','CTS','VBUS','SUSPENDb','SUSPEND','GND','CHR0']
dongle={(11-i,1):n for i,n in enumerate(LEFT)}; dongle.update({(11-i,7):n for i,n in enumerate(RIGHT)})
parts={'LED':{'A':(1,3),'K':(1,4)},'RX':{'C':(1,5),'E':(1,6)},'R1':{'1':(2,4),'2':(6,4)},'R2':{'1':(9,6),'2':(7,3)}}
NET={'GND':'GND','RXD':'RXD','TXD':'TXD','VDD':'3.3 V'}
runs=[('3.3 V','wire',[(11,1),(11,3),(1,3)]),('TXD','wire',[(10,7),(10,4),(6,4)]),('RXD','wire',[(9,7),(9,5),(1,5)]),('GND','wire',[(3,7),(3,6),(1,6)]),('LED-','blob',[(2,4),(1,4)])]
want=[{'LED.A','VDD11_1','R2.2'},{'LED.K','R1.1'},{'R1.2','TXD10_7'},{'RX.C','R2.1','RXD9_7'},{'RX.E','GND3_7'}]
COL={'3.3 V':'#C0392B','LED-':'#B9770E','TXD':'#1F6FB2','RXD':'#1E8449','GND':'#333333'}
def cells(pts):
    out=[]
    for a,b in zip(pts,pts[1:]):
        assert a[0]==b[0] or a[1]==b[1]
        n=abs(a[0]-b[0])+abs(a[1]-b[1]); out+=[(a[0]+(b[0]-a[0])*i//n,a[1]+(b[1]-a[1])*i//n) for i in range(n+1)]
    return out
def check():
    own={}; par={}
    def f(x):
        par.setdefault(x,x)
        while par[x]!=x: x=par[x]
        return x
    for net,kind,pts in runs:
        cs=cells(pts)
        for c in cs:
            assert own.setdefault(c,net)==net,('nets cross',c); par[f(c)]=f(cs[0])
            if c in dongle: assert NET.get(dongle[c])==net,('runs over a dongle pin',c,dongle[c])
    pins={f'{p}.{k}':v for p,d in parts.items() for k,v in d.items()}
    assert not set(pins.values())&set(dongle) and len(set(pins.values()))==len(pins)
    pins.update({f'{n}{r}_{c}':(r,c) for (r,c),n in dongle.items() if (r,c) in own})
    g={}
    for n,v in pins.items(): g.setdefault(f(v),set()).add(n)
    assert sorted(map(sorted,g.values()))==sorted(map(sorted,want)),g
    print('connections OK, no crossings:',sorted(map(sorted,g.values())))
    print('wires',sum(k=='wire' for _,k,_ in runs),'bridges',sum(k=='blob' for _,k,_ in runs),f'board {W:.1f} x {L:.1f} mm')
def draw(c,ox,oy,s,view):
    k=s*MM; m=view=='solder'; X=lambda x:ox+((W-x) if m else x)*k; Y=lambda y:oy+y*k
    c.setLineWidth(.8); c.setStrokeColor(H('#222222')); c.setFillColor(H('#FBF7EC')); c.rect(ox,oy,W*k,L*k,fill=1)
    for r in range(1,ROWS+1):
        for q in range(1,COLS+1):
            c.setFillColor(H('#FFFFFF')); c.setStrokeColor(H('#B8AF98')); c.setLineWidth(.5); c.circle(X(px(q)),Y(py(r)),.75*k,fill=1)
    used=set().union(*[cells(p) for _,_,p in runs])
    netof={}
    for n,_,p in runs:
        for q in cells(p): netof[q]=n
    if view=='cut':
        for (r,q) in dongle: c.setFillColor(H('#222222')); c.circle(X(px(q)),Y(py(r)),.45*k,fill=1,stroke=0)
        return
    if m:
        c.setLineCap(1); c.setLineJoin(1)
        for net,kind,pts in runs:
            c.setStrokeColor(H(COL[net])); c.setLineWidth((1.0 if kind=='wire' else 1.9)*k)
            p=c.beginPath(); p.moveTo(X(px(pts[0][1])),Y(py(pts[0][0])))
            for a in pts[1:]: p.lineTo(X(px(a[1])),Y(py(a[0])))
            c.drawPath(p)
        c.setLineCap(0)
    else:
        import math
        def res(n,lab):
            (r1,c1),(r2,c2)=parts[n]['1'],parts[n]['2']; x1,y1,x2,y2=X(px(c1)),Y(py(r1)),X(px(c2)),Y(py(r2)); a=math.degrees(math.atan2(y2-y1,x2-x1)); d=math.hypot(x2-x1,y2-y1)
            c.saveState(); c.translate(x1,y1); c.rotate(a); c.setStrokeColor(H('#777777')); c.setLineWidth(.6*k); c.line(0,0,d,0)
            c.setFillColor(H('#E3CFA4')); c.setStrokeColor(H('#5C4A21')); c.setLineWidth(.8); c.roundRect(d/2-3.15*k,-1.2*k,6.3*k,2.4*k,.8*k,fill=1)
            if s>2: c.setFillColor(H('#222222')); c.setFont('Helvetica-Bold',8.5); c.drawCentredString(d/2,-3,lab)
            c.restoreState()
        res('R1','R1 150'); res('R2','2x 10k')
        y0,y1=Y(py(2)-1.1),Y(py(11)+1.25)
        c.setFillColor(Color(.12,.45,.25,alpha=.13)); c.setStrokeColor(H('#1B6B3A')); c.setLineWidth(1.2); c.setDash(4,2)
        c.rect(X(px(4)-8.8),y0,17.6*k,y1-y0,fill=1); c.setDash()
        c.setFillColor(Color(.75,.75,.75,alpha=.6)); c.setStrokeColor(H('#555555')); c.setLineWidth(.8); c.rect(X(px(4)-3.85),Y(py(11)+1.3-7),7.7*k,7*k,fill=1)
        if s>2:
            c.setFillColor(H('#222222')); c.setFont('Helvetica-Bold',9); c.drawCentredString(X(px(4)),Y(py(10.6)),'USB')
        for col,(q1,q2) in(('#DDEBF7',(3,4)),('#3A3A3A',(5,6))):
            x=(px(q1)+px(q2))/2; c.setStrokeColor(H('#777777')); c.setLineWidth(.5*k)
            for q in(q1,q2): c.line(X(px(q)),Y(py(1)),X(px(q)),Y(-.6))
            c.setFillColor(H(col)); c.setStrokeColor(H('#222222')); c.setLineWidth(.8); c.rect(X(x-1.9),Y(-1.6),3.8*k,1.0*k,fill=1); c.roundRect(X(x-1.5),Y(-5.6),3*k,4.1*k,1.45*k,fill=1)
        c.setFillColor(H('#111111')); c.rect(X(px(4.5))-.45*k,Y(-5.6),.9*k,5.4*k,fill=1,stroke=0)
    for (r,q),n in dongle.items():
        on=(r,q) in used; c.setFillColor(H(COL[netof[(r,q)]]) if on else H('#9A9A9A')); c.setStrokeColor(H('#FFFFFF')); c.setLineWidth(.5)
        z=(.85 if on else .5)*k; c.rect(X(px(q))-z,Y(py(r))-z,2*z,2*z,fill=1)
    for p,d in parts.items():
        for n,rc in d.items(): c.setFillColor(H(COL[netof[rc]])); c.setStrokeColor(H('#FFFFFF')); c.setLineWidth(.5); c.circle(X(px(rc[1])),Y(py(rc[0])),.8*k,fill=1)
    if s>2:
        c.setFillColor(H('#444444')); c.setFont('Helvetica',7.5)
        for r in range(1,ROWS+1): c.drawRightString(ox-5,Y(py(r))-2.5,str(r))
        for q in range(1,COLS+1): c.drawCentredString(X(px(q)),oy+L*k+4,str(q))
def text(c,x,y,t,size=10,bold=False,col='#222222',center=False):
    c.setFillColor(H(col)); c.setFont('Helvetica-Bold' if bold else 'Helvetica',size); (c.drawCentredString if center else c.drawString)(x,y,t)
def build(out):
    c=canvas.Canvas(out,pagesize=letter); c.setTitle('Fluke 189 IR head, in-line, CP2102N mini on perfboard'); PH=letter[1]
    text(c,48,PH-46,'Fluke 189 IR head: in-line version',17,True)
    text(c,48,PH-64,'USB leaves straight out the back. Enlarged 3.2x. Holes are 0.1 in (2.54 mm) apart.',10,col='#444444')
    s=3.2; k=s*MM; w=W*k; oy=364; a,b=80,336
    for x,t,v in((a,'Component side','top'),(b,'Solder side (mirrored)','solder')): text(c,x+w/2,oy+L*k+22,t,12,True,center=True); draw(c,x,oy,s,v)
    text(c,a+px(3.5)*k-34,oy-66,'IR LED',9.5,True,center=True); text(c,a+px(3.5)*k-36,oy-78,'long 3, short 4',8.5,center=True)
    text(c,a+px(5.5)*k+34,oy-66,'Receiver',9.5,True,center=True); text(c,a+px(5.5)*k+36,oy-78,'short 5, long 6',8.5,center=True)
    text(c,a+w/2,oy-94,'Toward the meter',9,center=True,col='#444444')
    text(c,b,oy-22,'Thin line = wire. Short thick bar = solder bridge.',9)
    text(c,b,oy-35,'Square pads are dongle pins; colored ones are used.',9)
    y=248; text(c,48,y,'Solder side: 4 wires and 1 bridge. Numbers are (row, column).',11,True); y-=17
    for n,t in(('3.3 V','Wire:  VDD pin (11,1) across to (11,3), down to (1,3)'),('TXD','Wire:  TXD pin (10,7) across to (10,4), down to (6,4)'),('RXD','Wire:  RXD pin (9,7) across to (9,5), down to (1,5)'),
      ('GND','Wire:  GND pin (3,7) across to (3,6), down to (1,6)'),('LED-','Bridge:  (2,4) to (1,4)')):
        c.setFillColor(H(COL[n])); c.rect(48,y-1,9,9,fill=1,stroke=0); text(c,64,y,t,9.5); y-=14.5
    y-=5; text(c,48,y,'Component side',11,True); y-=16
    for t in('R1 (150 ohm) goes in (2,4) and (6,4). Its long lead can be the TXD wire to (10,7).','R2 is two 10k resistors in parallel, both in holes (7,3) and (9,6), under the dongle.','The component side faces the FRONT of the meter: LED on the left, receiver on the right.','For the printed enclosure, solder the dongle straight in, no sockets, with a 3 mm gap to the board for R1 and R2.','Trim the solder side to under 2 mm. Bend the IR legs 6.5 mm up from the board, then toward the meter.','Do not touch VREGIN at (9,1). It can carry 5 V. The TXD wire must not touch column 3 or 5.','Lean the IR legs half a hole (1.27 mm) left so the LED and receiver center on the USB port.'): text(c,48,y,t,9.5); y-=14
    c.showPage()
    text(c,48,PH-46,'True-size templates',17,True); text(c,48,PH-64,'Print at 100% (actual size). Measure the bar below before you cut anything.',10,col='#444444')
    c.setStrokeColor(H('#111111')); c.setLineWidth(1); x=48; y=PH-96; c.line(x,y,x+50*MM,y)
    for i in range(0,51,10): c.line(x+i*MM,y-4,x+i*MM,y+4)
    text(c,x+50*MM+8,y-3,'50 mm',9.5); oy=PH-260
    for x,v,t in((70,'cut','Cut and pin check'),(240,'top','Component side'),(410,'solder','Solder side')): draw(c,x,oy,1,v); text(c,x+W*MM/2,oy+L*MM+10,t,10,True,center=True)
    y=oy-46
    for t in(f'Board: {W:.1f} x {L:.1f} mm (0.80 x 1.20 in). Cut through the row of holes just outside the 7 x 11 holes you keep.','Black dots on the first template are the 20 dongle pins. Lay your dongle on it: every pin should land on a dot.','LED and receiver centers are 5.08 mm (0.2 in) apart.'): text(c,48,y,t,9.5); y-=15
    c.save()
check(); build(sys.argv[1])
