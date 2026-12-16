"""The 525 adapter supports the legacy triple and the exact ABCD experiment."""
from copy import deepcopy
from pathlib import Path
from unittest import TestCase

from luo_v2_bt import rehearsal, dry_run
from offline import read_json


class FourTests(TestCase):
    def test_ports_and_legacy(self):
        self.assertEqual(rehearsal.local_ports(None), (0,0,0))
        ports = [18091,18092,18093,18094]
        self.assertEqual(rehearsal.local_ports(ports,count=4), tuple(ports))
        for bad in (ports[:3],ports[:3]+[18091],ports[:3]+[True],ports[:3]+[65535]):
            with self.assertRaises(ValueError):
                rehearsal.local_ports(bad,count=4)

    def test_owner_exclusion_is_both_directions(self):
        from luo_v2_bt.roster_four import validate
        hot = ["0x"+f"{i:02x}"*32 for i in range(1,6)]
        owner, other = ["0x"+x*32 for x in ("ab","cd")]
        s = dict(netuid=525,count=5,owner=owner,primary=hot[0],keys=hot,
                 reverse=list(range(5)),owners=[owner]*4+[other],
                 owned=hot[:4],d_owned=[hot[4]],d_block=8651637,registered=7515279)
        validate(s, hot, owner, other)
        for k,v in (("primary",hot[2]),("keys",hot[:4]+[hot[2]]),("reverse",[0,1,2,3,3]),
                    ("owned",hot),("owned",hot[:2]),("owners",[owner]*5),("owners",[owner]*4+[hot[2]]),
                    ("count",4),("count",6),("d_block",8651638),("registered",1),("netuid",526),
                    ("d_owned",[]),("d_owned",[hot[4],hot[3]])):
            with self.subTest(k=k),self.assertRaises(ValueError):
                validate(dict(s,**{k:v}),hot,owner,other)

    def test_round_two_positive_only(self):
        ledger = dict(total_units=100,unearned_units=80,miners=[
            dict(uid=i,round_gate=1,contribution_units=x) for i,x in enumerate([0,0,5,15],1)])
        self.assertEqual(dry_run.ordinary_four(ledger),([3,4],[21845,65535]))
        for k,v in (("uid",3),("uid",0),("contribution_units",-1),("round_gate",0)):
            bad=deepcopy(ledger)
            bad["miners"][3][k]=v
            with self.assertRaises(ValueError):
                dry_run.ordinary_four(bad)
        with self.assertRaises(ValueError):
            dry_run.ordinary_four(dict(ledger,unearned_units=79))

    def test_transport_crosschecks_worker_and_journal(self):
        ports=[18091,18092,18093,18094]
        events=[dict(received_uid=i,message=dict(phase=p,contribution_id=f"x{i}"))
                for p in ("commit","reveal") for i in range(1,5)]
        rows=[dict(uid=e["received_uid"],phase=e["message"]["phase"],
                   contribution_id=e["message"]["contribution_id"],http_status=200,
                   pid=100+e["received_uid"],port=18090+e["received_uid"]) for e in events]
        r=dict(bundle={"events":events},worker_exit_codes={i:0 for i in range(1,5)},
               validator_pid=50,responses=rows)
        dry_run.check_exchange(r,r["bundle"],ports)
        for k,v in (("uid",2),("pid",50),("port",18091),("http_status",500)):
            bad=deepcopy(r)
            bad["responses"][-1][k]=v
            with self.assertRaises(ValueError):
                dry_run.check_exchange(bad,r["bundle"],ports)
