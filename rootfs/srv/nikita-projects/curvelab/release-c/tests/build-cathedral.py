"""Build an original CurveLab drawing as editable cubic geometry."""
import json
from math import cos, sin, tau
from pathlib import Path

GOLD, LIGHT, AMBER = '#efb86e', '#fff1be', '#ec8653'
BLUE, AQUA, PINK, INDIGO = '#4789e1', '#5be3ec', '#e47eae', '#44589d'


def cathedral():
    steps = []

    def section(key, name):
        steps.append({'key': key, 'name': name, 'objects': []})

    def curve(a, b, c, d, color=GOLD, width=1.6):
        def point(p):
            return [round(500 + p[0], 3), round(p[1], 3)]
        steps[-1]['objects'].append(dict(kind='curves', p0=point(a), c1=point(b), c2=point(c), p3=point(d),
                                        width=width, color=color))

    def line(a, b, color=GOLD, width=1.6):
        curve(a, a, b, b, color, width)

    def arch(x, top, spring, base, span, color, width=1.6):
        for side in (-1, 1):
            p = x + side * span
            curve((x, top), (x + side * span * .68, top + .34 * (spring - top)),
                  (p, top + .6 * (spring - top)), (p, spring), color, width)
            if spring != base:
                line((p, spring), (p, base), color, width)

    def star(x, y, radius, color):
        line((x, y-radius), (x, y+radius), color, 2)
        line((x-radius*.55, y), (x+radius*.55, y), color, 2)

    def polar(x, y, a, r, offset=0):
        return x + cos(a)*r - sin(a)*offset, y + sin(a)*r + cos(a)*offset

    def ring(x, y, radius, color, width):
        for i in range(4):
            a = i*tau/4
            b = a+tau/4
            k = radius*.55228475
            curve(polar(x,y,a,radius), polar(x,y,a,radius,k), polar(x,y,b,radius,-k),
                  polar(x,y,b,radius), color, width)

    def petal(x, y, a, inner, outer, half, color, width):
        def at(r, t=0): return polar(x, y, a, r, t)
        for side in (-1, 1):
            curve(at(inner), at(inner+(outer-inner)*.44, half*side),
                  at(outer-(outer-inner)*.24, half*side), at(outer), color, width)

    section('vault', 'vault')
    for i, tint in enumerate((INDIGO, BLUE, GOLD, AMBER, LIGHT)):
        arch(0, 40+i*18, 535, 953, 334-i*14, tint, (1.4, 3, 2, 1, 2.8)[i])
    for s in (-1, 1):
        for dx in (0, 14, 54):
            curve((s*(466+dx), 35), (s*380, 125), (s*318, 202), (s*282, 306), INDIGO if dx else BLUE, 1.5)
        for dx in (0, 14, 54):
            curve((s*500, 300+dx), (s*379, 374), (s*360, 444), (s*335, 536), BLUE if dx else GOLD, 1.3)
        for y in (335, 535, 548, 890, 899, 927, 952):
            line((s*272,y), (s*339,y), GOLD if y not in (335,548,899) else AMBER, 2)
        for d in (284, 306, 328):
            star(s*d, 580, 13, LIGHT)
            line((s*d, 610), (s*d, 867), BLUE, 1)
    star(0, 171, 37, LIGHT)
    for dx in (-55, -29, 29, 55):
        star(dx, 176+abs(dx)*.8, 8, GOLD)

    section('rose', 'rose')
    y = 474
    for r, tint, w in [(240,BLUE,1.4),(231,GOLD,3),(224,LIGHT,1.2),(204,BLUE,2),(198,AQUA,2),
                        (174,INDIGO,2),(112,GOLD,2),(106,AMBER,1),(43,LIGHT,2),(37,GOLD,1.4),(12,LIGHT,3)]:
        ring(0,y,r,tint,w)
    for i in range(12):
        a = i*tau/12
        b = a+tau/24
        petal(0,y,a,43,196,45,AQUA if i%2 else BLUE,3)
        petal(0,y,a,63,179,25,LIGHT if i%2 else PINK,2)
        petal(0,y,b,109,193,24,GOLD,2)
        petal(0,y,b,13,105,19,PINK if i%2 else AMBER,2)
        line(polar(0,y,a,125), polar(0,y,a,156),LIGHT,3)
        ring(*polar(0,y,b,152), 7, AQUA, 2)
    section('halo', 'halo')
    for i in range(48):
        a = tau*i/48
        line(polar(0,y,a,204), polar(0,y,a,224 if not i%2 else 215), GOLD if i%2 else LIGHT, 1.7)
    for side in (-1, 1):
        for d, h in ((245, 302), (205, 244), (243, 644), (191, 677)):
            star(side*d, h, 11, AQUA)
        for z in range(3):
            x = side*(247-z*34)
            top = 578+z*48
            line((x, 719), (x, top), BLUE, 1.4)

    section('glass', 'glass')
    for i in range(-3,4):
        x = i*73
        top = 723-abs(i)**2*6
        arch(x, top, 796, 929, 34, GOLD, 2)
        arch(x, top+15, 800, 927, 27, BLUE, 3)
        arch(x, top+34, 807, 927, 17, AQUA if i%2 else PINK, 2)
        petal(x,0,tau/4,809,915,16,LIGHT,1.4)
        star(x, 786-abs(i)*7, 9, LIGHT)
    for y0 in (929,936,953):
        line((-272,y0),(272,y0), LIGHT if y0 == 929 else AMBER, 2)

    section('aisles', 'aisles')
    for s in (-1,1):
        for i, tint in enumerate((BLUE,GOLD,AQUA)):
            arch(s*411, 450+i*36, 655, 978, 64-i*11, tint, 2)
        ring(s*411, 630, 29, LIGHT, 2)
        for i in range(6):
            petal(s*411,630,tau*i/6,2,28,8,PINK if i%2 else AQUA,1.6)
        for d in (-19, 19):
            arch(s*411+d, 677, 752, 954, 15, AMBER, 1.7)
            petal(s*411+d, 0, tau/4, 748,944,14,AQUA,2)
        for z in (971,984):
            line((s*336,z-20),(s*491,z+10),GOLD,2)
        for dx in (0, 19, 38):
            star(s*(392+dx), 404+abs(19-dx)*1.5, 6 if dx!=19 else 18, LIGHT)

    section('reflections', 'reflections')
    for k in (0,1,2,3,4,5):
        y = 960 + k*k*5.8
        line((-272-k*52,y), (272+k*52,y), BLUE if k%2 else INDIGO, 1.4)
    for x in range(-4,5):
        line((x*66,953), (x*154,1135), INDIGO if x else GOLD, 1.6)
    for i in range(-3,4):
        for k in range(7):
            y = 962+2.7*k*k
            x = i*(71+0.29*(y-962))
            w = ((i*i+3*k)%7+2)*2
            line((x-w,y), (x+w,y), (GOLD,BLUE,AQUA,AMBER)[(i*i+k)%4], 1.8)
    return steps


def build():
    curves = []
    for layer in cathedral():
        for item in layer['objects']:
            index = len(curves) + 1
            curves.append(dict(color=item['color'], detached=True, selected=False,
                               p0=item['p0'], c1=item['c1'], c2=item['c2'], p3=item['p3'],
                               strokeColor=item['color'], strokeWidth=item['width'], id=index, _order=index))
    return dict(version=5, circles=[], curves=curves, ellipses=[], corners=[], formulas=[], links=[],
                mode='g2', tension=0.37, nextOrder=len(curves)+1, view=dict(x=0,y=0,w=1000,h=1160))


if __name__ == '__main__':
    print(json.dumps(build(), separators=(',', ':')))
