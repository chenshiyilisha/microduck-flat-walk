import sys, time
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
pid=32  # head_yaw: 不动身体平衡，最安全的探针
def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n)
    return q.hex() if q else None
print('START pos=%s reg48-53=%s reg41=%s reg46=%s reg55=%s reg40=%s' % (
    pos(),rd(48,5),rd(41,1),rd(46,2),rd(55,1),rd(40,1)))

# 0) 开扭矩 reg40=1（daemon 停止时会关扭矩）
write_u8(t,pid,40,1)
print('TORQUE ON reg40=%s' % rd(40,1))

# 1) 解锁 reg55=0
write_u8(t,pid,55,0)
print('UNLOCK reg55=%s' % rd(55,1))

# 2) 按源码期望配置：P=1000(保留) D=32 I=0；加速度=64；速度=3000
write_bytes(t,pid,48,[0xe8,0x03,32,0,0])   # reg48..52 = P=1000,D=32,I=0
write_u8(t,pid,41,64)                       # 加速度 64
write_bytes(t,pid,46,[0xb8,0x0b])          # 速度 3000
print('CONFIG reg48-53=%s reg41=%s reg46=%s' % (rd(48,5),rd(41,1),rd(46,2)))

# 3) 写 goal 到 1600（当前约 2082，差 -482 counts ≈ -42度）
write_bytes(t,pid,42,[0x40,0x06,0,0,0,0])  # 1600 = 0x0640
print('GOAL set reg42=%s' % rd(42,2))
for i in range(8):
    time.sleep(0.5)
    print('  t=%.1f pos=%s load=%s' % ((i+1)*0.5, pos(), rd(51,1)))

# 4) 恢复：goal=当前位置，lock=1（不改零位/标定）
cur=pos()
if cur is not None:
    lo=cur & 0xff; hi=(cur>>8)&0xff
    write_bytes(t,pid,42,[lo,hi,0,0,0,0])
write_u8(t,pid,55,1)
write_u8(t,pid,40,0)
print('RESTORED pos=%s reg42=%s reg55=%s reg40=%s' % (pos(),rd(42,2),rd(55,1),rd(40,1)))
t.close()
