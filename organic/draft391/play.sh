# play.sh TAG [THREADS]: c1 without search plays /tmp/w/TAG.json/.npz on 4 cores -> /tmp/w/out/TAG.K.npz
. /tmp/w/env.sh; cd /home/user/private-repo; rm -f /tmp/w/out/$1.*.npz
for k in 0 1 2 3; do python3 organic/draft390/play.py /tmp/w/$1.json /tmp/w/$1.npz /tmp/w/out/$1 $k 4 2>&1 | grep -v cores | tail -3 & done; wait
