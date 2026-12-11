import sys
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query
t=Tty('/dev/ttyS2')
print('id   reg48-53(P,D,I?)   reg40 tq  reg41 acc  reg46 speed  reg55 lock   reg33 mode')
for pid in (20,22,24,30,31,32,10,12,14):
    p48=query(t,pid,48,5)
    print('%3d  %-22s %-8s %-10s %-12s %-10s' % (
        pid, p48.hex() if p48 else None,
        query(t,pid,40,1).hex() if query(t,pid,40,1) else None,
        query(t,pid,41,1).hex() if query(t,pid,41,1) else None,
        query(t,pid,46,2).hex() if query(t,pid,46,2) else None,
        query(t,pid,55,1).hex() if query(t,pid,55,1) else None))
t.close()
