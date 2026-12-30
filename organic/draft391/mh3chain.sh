cd /home/user/private-repo/organic/draft391; while ! grep -q DONE /tmp/w/mh3t0.log; do sleep 5; done
export DSET=mh3 TH=4; . /tmp/w/env.sh; unset OMP_NUM_THREADS
python3 rounds.py fit 1; bash /tmp/w/round.sh 1 80000 420; bash /tmp/w/round.sh 2 80000 420
python3 -u -W ignore rounds.py learn 3 420 > /tmp/w/mh3_l3.log 2>&1; python3 -W ignore final.py make 3 && bash play.sh mh3_fin && python3 -W ignore final.py read fin; echo CHAINDONE
