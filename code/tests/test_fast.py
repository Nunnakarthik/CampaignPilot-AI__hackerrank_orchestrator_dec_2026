import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from campaignpilot.config import Settings
from campaignpilot.groq import clients,cached
from campaignpilot.pacing import Pause,Schedule
from fast import Fast,Job,accept,index_references


def validate(raw):
    if raw.get("requirements")!=["term"]:
        raise ValueError()
    return raw


class FastExecution(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.cfg=Settings(provider="gemini",light_model="gemini-3.5-flash-lite")
        self.models=clients(self.cfg,self.root,cache_only=True)
        self.p=self.models["light"]
        self.p.cache_only=False
        self.batch=Fast([],None,None,None,self.models)
        self.jobs=[Job(key,"route",dict(sources={"term":key},source_ids_only=True,ads={ad:"copy"}),
                       "review",validate,self.root/key) for key,ad in [("left","ad_1"),("right","ad_2")]]
        self.good=dict(requirements=["term"],inspect=[],needs_test=False,needs_creative=False,deadline=None)

    def test_batch_partial_recovery(self):
        def respond(body):
            req=json.loads(body)
            cfg=req["generationConfig"]
            self.assertEqual(cfg["thinkingConfig"]["thinkingLevel"],"MINIMAL")
            props=cfg["responseJsonSchema"]["properties"]
            self.assertEqual(props["left"]["properties"]["inspect"]["items"]["enum"],["ad_1"])
            self.assertEqual(props["right"]["properties"]["inspect"]["items"]["enum"],["ad_2"])
            result=dict(left=self.good,right=dict(self.good,requirements=[]))
            return dict(choices=[dict(message=dict(content=json.dumps(result)),finish_reason="STOP")])
        self.p.send=respond
        self.batch.send(self.jobs)
        self.assertEqual(json.loads(self.jobs[0].path.read_text()),self.good)
        self.assertFalse(self.jobs[1].path.exists())
        self.assertEqual(self.p.accounting()["attempts"],1)

    def test_reference_resolution(self):
        data=dict(targets=["a","b"],ads=dict(columns=["ad_id","copy"],rows=[["a","Text"],["b","Copy"]]),
                  frames={"a":[dict(ledger={"0":"verified"},review=dict(verdict="supported")),
                               dict(ledger={"1":"uncertain"},review=dict(verdict="uncertain"))]})
        material,_,resolve=index_references(data,"",lambda x:x)
        self.assertEqual(material["reference_ids"],["a:copy","a:frames[0]:0","b:copy"])
        value=resolve(dict(recommendation=dict(ad="a",reference="a:frames[0]:0")))
        self.assertEqual(value["recommendation"]["reference"],"verified")
        with self.assertRaises(ValueError):
            resolve(dict(recommendation=dict(ad="b",reference="a:copy")))

    def test_no_transfer(self):
        self.assertEqual(accept(self.jobs,dict(left=dict(self.good,inspect=["Ad_2"]),unknown=self.good)),{})

    def test_interrupt_cache_survives(self):
        self.p.mock=lambda data:dict.fromkeys(data,self.good)
        with patch("campaignpilot.groq.ROOT",self.root):
            from campaignpilot.media import digest
            for j in self.jobs:
                material=["gemini",self.cfg.light_model,j.task,j.system,j.data]
                j.path=self.root/"responses"/(digest(json.dumps(material,sort_keys=True).encode())+".json")
            from campaignpilot.media import save
            def interrupt(path,value):
                if path==self.jobs[1].path:
                    raise KeyboardInterrupt()
                save(path,value)
            with patch("fast.save",side_effect=interrupt),self.assertRaises(KeyboardInterrupt):
                self.batch.send(self.jobs)
            self.p.mock=None
            self.p.cache_only=True
            j=self.jobs[0]
            self.assertEqual(cached(self.p,j.task,j.data,j.system,j.validate),self.good)
            self.assertFalse(self.jobs[1].path.exists())

    def test_pacing_pause_propagates(self):
        with patch.object(self.p,"extract",side_effect=Pause("quota")),self.assertRaises(Pause):
            self.batch.send(self.jobs)
        self.assertFalse(any(j.path.exists() for j in self.jobs))

    def test_configured_daily_cap_recovered(self):
        import time
        event=dict(time=time.time(),model=self.cfg.light_model,event="attempt",input=100)
        (self.root/"usage.jsonl").write_text(json.dumps(event)+"\n",encoding="utf8")
        with patch.dict("os.environ",CP_LIGHT_RPD="1"):
            p=clients(self.cfg,self.root,cache_only=True)["light"]
            p.schedule.rpm=p.schedule.tpm=0
            with self.assertRaises(Pause):
                p.schedule.reserve(100,lambda _:None)

    def test_small_budget_defers_to_single(self):
        self.p.schedule.tpm=100
        with patch.object(self.p,"extract") as extract:
            self.batch.send(self.jobs)
            extract.assert_not_called()

    def test_preparation_restores_clients(self):
        self.batch.archive=SimpleNamespace(retrieve=lambda key:None)
        with patch("fast.triage",side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):
            self.batch.collect(["left"],"route")
        self.assertFalse(self.p.cache_only)
        self.assertFalse(hasattr(self.p,"collect"))
        self.assertTrue(self.models["vision"].cache_only)

    def test_distinct_campaigns(self):
        self.batch.pending=["a","b","c"]
        self.batch.archive=SimpleNamespace(requests={key:("",dict(campaign_id=campaign))
            for key,campaign in zip(self.batch.pending,["one","one","two"])})
        with patch.object(self.batch,"collect",return_value=[]) as collect:
            self.batch.prepare("a")
            self.assertEqual(collect.call_args.args[0],["a","c"])
            self.batch.prepare("b")
            self.assertEqual(self.batch.seen,set(self.batch.pending))
