while ! grep -q ALLDONE /tmp/w/run.log; do sleep 2; done
. /tmp/w/env.sh; cd /home/user/private-repo
for part in 0 1; do for k in 0 1 2 3; do python3 /tmp/w/play.py /tmp/w/tr.json /tmp/w/tr.npz /tmp/w/tr.out $((part*4+k)) 8 2>&1 | grep -v cores | tail -3 & done; wait; done
echo ALLDONE2
