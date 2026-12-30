. /tmp/w/env.sh; cd /home/user/private-repo
r(){ for k in 0 1 2 3; do python3 /tmp/w/play.py $1 $2 $3 $k 4 2>&1 | grep -v cores | tail -3 & done; wait; }
r /tmp/w/g.json /tmp/w/g.npz /tmp/w/g.out
r /tmp/w/hum_mh3.json /tmp/w/sp_mh3.npz /tmp/w/sp_mh3.out
r /tmp/w/hum_fdn.json /tmp/w/sp_fdn.npz /tmp/w/sp_fdn.out
echo ALLDONE
