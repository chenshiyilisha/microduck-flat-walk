import sys, time, struct
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
pid=31  # head_pitch，刚验证过反馈灵敏
def pos():
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(a,n):
    q=query(t,pid,a,n)
    return q.hex() if q else None

start=pos()
print('START pos=%s' % start)
# 扭矩开（daemon 停了会关）
write_u8(t,pid,40,1)
print('tq=%s' % rd(40,1))

# 关键实验：6字节 goal，字节2/3 是速度，分别测试 0 / 100 / 500 / 3000
for speed in (0, 100, 500, 3000):
    target = start - 300  # 偏 300 counts (~26度)
    lo,hi = struct.pack('<H', target & 0xffff)
    sp_lo,sp_hi = struct.pack('<H', speed)
    payload=[lo,hi,sp_lo,sp_hi,0,0]
    write_bytes(t,pid,42,payload)
    print('speed=%-5d goal=%s reg42=%s' % (speed, target, rd(42,6)))
    for i in range(4):
        time.sleep(0.4)
        print('   t=%.1f pos=%s load=%s' % ((i+1)*0.4, pos(), rd(51,1)))
    # 恢复
    cur=pos()
    if cur is not None:
        lo2,hi2=struct.pack('<H',cur & 0xffff)
        write_bytes(t,pid,42,[lo2,hi2,0,0,0,0])
    time.sleep(0.3)

write_u8(t,pid,40,0)
print('DONE pos=%s' % pos())
t.close()
