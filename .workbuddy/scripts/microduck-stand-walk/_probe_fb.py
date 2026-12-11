import sys, time
sys.path.insert(0, '/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS

t = Tty('/dev/ttyS2')
for pid in (24, 30, 31, 32, 22, 12, 14):
    b = query(t, pid, 56, 11)
    print('id=%-3d fb56=%s' % (pid, b.hex() if b else None))
    for a in (12, 13, 49):
        q = query(t, pid, a, 1)
        print('   reg%-2d=%s' % (a, q.hex() if q else None))
t.close()
