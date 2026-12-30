. /tmp/w/env.sh; cd /tmp/w
while pgrep -f "round.py 3" >/dev/null; do sleep 1; done
python3 steps.py > steps.txt 2>&1
cp j3.json final.judge.json
python3 final.py shared > f_shared.txt 2>&1
python3 final.py own > f_own.txt 2>&1
python3 final.py p355 /home/user/private-repo/organic/bots/355/net.orgw > f_355.txt 2>&1
echo CHAINDONE > chain.done
