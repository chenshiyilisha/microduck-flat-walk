import sys, time, struct
sys.path.insert(0,'/home/radxa/md-rezero')
from md_rezero_0x0b import Tty, query, signed_mag, REG_POS, write_u8, write_bytes

t=Tty('/dev/ttyS2')
def pos(pid):
    q=query(t,pid,REG_POS,2)
    return signed_mag(q[0],q[1]) if q else None
def rd(pid,a,n):
    q=query(t,pid,a,n); return q.hex() if q else None

# 先把 id20 用大偏离拉到一个已知起点，再测小偏差收敛
pid=20
target=2048
write_u8(t,pid,40,1)
print('start pos=%s' % pos(pid))
for speed in (50,100,200,500):
    write_bytes(t,pid,42,[target&0xff,(target>>8)&0xff,speed&0xff,(speed>>8)&0xff,0,0])
    vals=[]
    for i in range(8):
        time.sleep(0.25)
        vals.append(pos(pid))
    print('speed=%-4d vals=%s final=%s err=%s' % (speed, vals, vals[-1], abs(vals[-1]-target) if vals[-1] else None))
# 恢复
write_u8(t,pid,40,0)
t.close()
