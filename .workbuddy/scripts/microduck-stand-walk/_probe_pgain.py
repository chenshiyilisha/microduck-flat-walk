import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, REG_TORQUE, write_u8, write_bytes

t=Tty('/dev/ttyS2')
def pos(pid):
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(pid,a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

pid=20
target=2048
print('servo %d initial pos=%s PDI=%s' % (pid,pos(pid),rd(pid,48,5)))
write_u8(t,pid,40,1)
write_u8(t,pid,55,0)   # unlock
# 扫 P 增益：1000(当前) / 2000 / 3000，D 保持 5，速度 100
for P in (1000, 2000, 3000, 4000):
    write_bytes(t,pid,48,[P&0xff,(P>>8)&0xff,5,0,0])
    write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,100,0,0,0])
    print('P=%-4d PDI=%s' % (P,rd(pid,48,5)))
    for i in range(5):
        time.sleep(0.3)
        print('  t=%.1f pos=%s load=%s' % ((i+1)*0.3,pos(pid),rd(pid,51,1)))
    # 恢复 goal 到当前
    cur=pos(pid)
    if cur:
        write_bytes(t,pid,42,[cur&0xff,(cur>>8)&0xff,100,0,0,0])
# 恢复 P=1000, lock
write_bytes(t,pid,48,[0xe8,0x03,5,0,0])
write_u8(t,pid,55,1)
write_u8(t,pid,40,0)
print('restored PDI=%s pos=%s' % (rd(pid,48,5),pos(pid)))
t.close()
