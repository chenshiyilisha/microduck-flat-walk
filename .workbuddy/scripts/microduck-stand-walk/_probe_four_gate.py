import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
def pos(pid):
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(pid,a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

# 4 颗拖门关节 + 它们的目标 raw
targets={24:1753, 31:1820, 30:1820, 14:2343}
for pid,target in targets.items():
    print('\n=== servo %d target=%d ===' % (pid,target))
    print('initial pos=%s tq=%s' % (pos(pid),rd(pid,40,1)))
    write_u8(t,pid,40,1)
    write_u8(t,pid,55,0)
    # 用 speed=100
    write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,100,0,0,0])
    for i in range(8):
        time.sleep(0.4)
        print('  t=%.1f pos=%s load=%s' % ((i+1)*0.4,pos(pid),rd(pid,51,1)))
    write_u8(t,pid,55,1)
    write_u8(t,pid,40,0)
t.close()
