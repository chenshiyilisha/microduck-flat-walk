import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
pid=31
target=1820
def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

print('start pos=%s MODE=%s' % (pos(),rd(33,1)))
write_u8(t,pid,40,1)
write_u8(t,pid,55,0)

for mode in (0, 1, 2, 3, 4, 5):
    write_u8(t,pid,33,mode)   # EEPROM 运行模式
    time.sleep(0.1)
    write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,100,0,0,0])
    print('MODE=%d (readback=%s) pos0=%s' % (mode,rd(33,1),pos()))
    for i in range(4):
        time.sleep(0.3)
        print('   t=%.1f pos=%s goalRB=%s load=%s' % ((i+1)*0.3,pos(),rd(67,2),rd(60,2)))
    # 恢复：goal 对准当前
    cur=pos()
    if cur: write_bytes(t,pid,42,[cur&0xff,(cur>>8)&0xff,100,0,0,0])

# 恢复 mode=0, lock, torque off
write_u8(t,pid,33,0)
write_u8(t,pid,55,1)
write_u8(t,pid,40,0)
print('restored MODE=%s pos=%s' % (rd(33,1),pos()))
t.close()
