import sys, time, struct
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, REG_TORQUE, write_u8, write_bytes

t=Tty('/dev/ttyS2')
def pos(pid):
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(pid,a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

for pid in (20, 31):
    print('\n=== servo %d ===' % pid)
    print('initial pos=%s tq=%s lock=%s goal=%s' % (pos(pid),rd(pid,40,1),rd(pid,55,1),rd(pid,42,6)))
    # 完整扭矩重启序列
    write_u8(t,pid,40,0); time.sleep(0.05)
    write_u8(t,pid,40,1); time.sleep(0.05)
    print('after tq cycle: tq=%s pos=%s' % (rd(pid,40,1),pos(pid)))
    # 大偏离目标，speed=100（已验证有效的速度）
    target = 2048 if pid==20 else 1820
    write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,100,0,0,0])
    print('goal written reg42=%s' % rd(pid,42,6))
    for i in range(8):
        time.sleep(0.4)
        print('  t=%.1f pos=%s load=%s' % ((i+1)*0.4,pos(pid),rd(pid,51,1)))
    write_u8(t,pid,40,0)
t.close()
