import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, frame, write_u8, write_bytes

REG_WRITE=0x04
ACTION=0x05
pid=31   # head_pitch
target=1820

t=Tty('/dev/ttyS2')
def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

print('start pos=%s goal=%s goalRB=%s' % (pos(),rd(42,2),rd(67,2)))
write_u8(t,pid,40,1)
write_u8(t,pid,55,0)

# 方法A: REG_WRITE 缓存 goal + ACTION 广播触发
rx=t.xfer(frame(pid,REG_WRITE,bytes([42,target&0xff,(target>>8)&0xff,100,0,0,0])),6)
print('REG_WRITE rx=%s status=%s' % (rx.hex() if rx else None, rx[4] if rx and len(rx)>4 else None))
rx=t.xfer(frame(254,ACTION,b''),6)   # 广播 ACTION
print('ACTION rx=%s goal=%s goalRB=%s' % (rx.hex()[:30] if rx else None,rd(42,2),rd(67,2)))
for i in range(8):
    time.sleep(0.4)
    print('  t=%.1f pos=%s load=%s goalRB=%s' % ((i+1)*0.4,pos(),rd(60,2),rd(67,2)))

write_u8(t,pid,55,1)
write_u8(t,pid,40,0)
t.close()
