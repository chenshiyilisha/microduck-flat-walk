import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8

t=Tty('/dev/ttyS2')
pid=32
def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n)
    return q.hex() if q else None

print('TORQUE_EFFECT probe on servo %d' % pid)
print('initial: pos=%s tq=%s load=%s current=%s' % (pos(),rd(40,1),rd(51,1),rd(56,1)))
# 写 torque=1 后高频回读
write_u8(t,pid,40,1)
for i in range(5):
    time.sleep(0.2)
    print('  tq after %dms: reg40=%s load=%s current=%s pos=%s' % (
        (i+1)*200,rd(40,1),rd(51,1),rd(56,1),pos()))
# 关键：写 torque=1 时是否有 ack 状态字节
from md_rezero_0x0b import frame, status_byte
tx=frame(pid,3,bytes([40,1]))
rx=t.xfer(tx,6)
print('write tq=1 raw rx=%s status=%s' % (rx.hex() if rx else None, status_byte(rx) if rx else None))
print('reg40 now=%s' % rd(40,1))
write_u8(t,pid,40,0)
t.close()
