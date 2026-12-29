"""Relay identity, bounded response and cancellation regressions; local only."""
import json
import threading
import unittest

from engineering_bridge.network_poller import NetworkPoller, verify_envelope
from engineering_bridge.relay_adapter import RelayAdapter, RelayClient
from engineering_bridge.store import sha256_hex


def item(mid="review-1", **changes):
    body={"verdict":"revise","summary":"fixture","findings":[],"instructions":[]}
    obj={"programme_id":"p","cycle_id":"c","message_id":mid,"sender":"reviewer",
         "body":body,"payload_sha256":sha256_hex(json.dumps(body,sort_keys=True)),
         "reply_to":"report-1","report_sha256":"a"*64,"submitted_at":1.0}
    obj.update(changes)
    return obj


class FixtureClient:
    programme_id="p"
    token_env="FIXTURE_RELAY"
    def __init__(self, items=()):
        self.items=list(items)
        self.acks=[]
        self.writes=[]
        self.queries=0
        self.receipt=None
        self.read_error=False
        self.ack_error=False
    def get_pending_review(self):
        self.queries+=1
        if self.read_error:
            raise OSError("fixture private error")
        return {"ok":True,"data":{"items":self.items}}
    def acknowledge_message(self,mid):
        self.acks.append(mid)
        if self.ack_error:
            raise OSError("fixture lost acknowledgement")
        return self.receipt or {"ok":True,"data":{"message_id":mid,"acknowledged":True}}
    def submit_report(self,envelope):
        self.writes.append(envelope)
        return self.receipt or {"ok":True,"data":{"duplicate":False,"message_id":envelope["message_id"]}}


class RelayBoundaryTests(unittest.TestCase):
    def test_poll_callback_cannot_rewrite_ack_identity_or_payload(self):
        for key,val in (("message_id","other-message"),("body",{"rewritten":1})):
            c=FixtureClient([item()])
            def mutate(detached):
                detached[key]=val
                return True
            result=NetworkPoller(c,role="executor",persist_and_validate=mutate).once()
            self.assertEqual(result,{"status":"HELD","acked":0,"held":1})
            self.assertEqual(c.acks,[])
            self.assertEqual(c.items,[item()])

    def test_wrong_ack_and_transport_failure_do_not_count_or_retry(self):
        for receipt in ({"ok":True,"data":{"message_id":"wrong","acknowledged":True}},
                        {"ok":True,"data":{"message_id":"review-1","acknowledged":1}},
                        {"ok":True,"data":[]}, {"ok":1,"data":{"message_id":"review-1","acknowledged":True}}):
            c=FixtureClient([item()])
            c.receipt=receipt
            result=NetworkPoller(c,role="executor",persist_and_validate=lambda _:True).once()
            self.assertEqual(result["acked"],0)
            self.assertEqual(result["held"],1)
            self.assertEqual(c.acks,["review-1"])
            self.assertFalse(RelayAdapter(c).ack("review-1")["ok"])
        c=FixtureClient([item()]);c.ack_error=True
        self.assertEqual(NetworkPoller(c,role="executor",persist_and_validate=lambda _:True).once()["held"],1)
        self.assertEqual(c.acks,["review-1"])
        c.read_error=True
        self.assertEqual(NetworkPoller(c,role="executor",persist_and_validate=lambda _:True).once()["status"],"UNAVAILABLE")

    def test_duplicate_ids_held_and_other_valid_item_delivered(self):
        c=FixtureClient([item(),item(body={"changed":True}),item("review-2")])
        seen=[]
        result=NetworkPoller(c,role="executor",persist_and_validate=lambda m:seen.append(m["message_id"]) is None).once()
        self.assertEqual(result,{"status":"HELD","acked":1,"held":2})
        self.assertEqual(seen,["review-2"])
        self.assertEqual(c.acks,["review-2"])
        self.assertEqual([m.external_id for m in RelayAdapter(c).poll()],["review-2"])

    def test_invalid_relay_data_not_truncated_or_given_invented_identity(self):
        for changes in ({"programme_id":"foreign"},{"message_id":None},{"sender":"owner"},
                        {"payload_sha256":"0"*64},{"report_sha256":None},{"reply_to":None},
                        {"submitted_at":float("nan")},{"submitted_at":True},
                        {"body":{"alias":(1,2)}},{"body":{1:"key-alias"}},
                        {"extra":"untrusted"}):
            c=FixtureClient([item(**changes)])
            self.assertFalse(verify_envelope(c.items[0],"p","review"))
            self.assertEqual(RelayAdapter(c).poll(),[])
            self.assertEqual(NetworkPoller(c,role="executor",persist_and_validate=lambda _:True).once()["acked"],0)
            self.assertEqual(c.acks,[])
        c=FixtureClient([item(str(i)) for i in range(21)])
        self.assertEqual(RelayAdapter(c).poll(),[])
        self.assertEqual(NetworkPoller(c,role="executor",persist_and_validate=lambda _:True).once()["status"],"INVALID_BATCH")

    def test_stop_event_checked_before_ack_and_zero_run_is_noop(self):
        c=FixtureClient([item()]);stop=threading.Event()
        def persist(_):
            stop.set()
            return True
        worker=NetworkPoller(c,role="executor",persist_and_validate=persist)
        self.assertEqual(worker.run(stop,max_checks=0),0)
        self.assertEqual(c.queries,0)
        with self.assertRaises(ValueError):worker.run(stop,max_checks=True)
        self.assertEqual(worker.run(stop,max_checks=1),1)
        self.assertEqual(c.acks,[])
        self.assertEqual(c.queries,1)
        def unavailable_stop():raise OSError("local control unavailable")
        self.assertEqual(NetworkPoller(c,role="executor",persist_and_validate=lambda _:True,
                                       stop_requested=unavailable_stop).once()["status"],"STOPPED")
        self.assertEqual(c.queries,1)

    def test_relay_client_strict_response_body_and_status(self):
        for status,body in ((200,'{"items":[],"items":[1]}'),(200,'{"items":[NaN]}'),
                            (200,'{"items":[1e999]}'),(200,'[]'),(200,''),
                            (200,'{"pad":"'+"x"*500_010+'"}'),(101,'{}'),
                            (True,'{}'),(-1,'{}'),("200",'{}')):
            with self.subTest(status=status,body=body[:25]):
                client=RelayClient("https://fixture.invalid","p",http_get=lambda *_,s=status,b=body:(s,{},b))
                self.assertFalse(client.get_pending_review()["ok"])
        client=RelayClient("https://fixture.invalid","p",http_get=lambda *_:(200,{},'{"items":[]}'))
        self.assertTrue(client.get_pending_review()["ok"])
        for timeout in (False,0,-1,121,float("nan"),float("inf")):
            with self.assertRaises(ValueError):RelayClient("https://fixture.invalid","p",timeout_s=timeout)
        for url in (" https://fixture.invalid","https://fixture.invalid:99999",
                    "https://fixture.invalid:0","https://fixture.invalid/white space"):
            with self.assertRaises(ValueError):RelayClient(url,"p")
        limited=RelayClient("https://fixture.invalid","p",http_get=lambda *_:(429,{},'{}'))
        self.assertTrue(limited.get_pending_review()["retryable"])

    def test_report_requires_exact_server_receipt_and_scope(self):
        c=FixtureClient()
        base={"message_id":"report-1","cycle_id":"c","programme_id":"p","kind":"engineering_report",
              "idempotency_key":"local-1","body":{"report":1}}
        adapter=RelayAdapter(c)
        self.assertTrue(adapter.send(base).ok)
        for receipt in ({"ok":True,"data":{"message_id":"wrong","duplicate":False}},
                        {"ok":True,"data":{"message_id":"report-1","duplicate":1}},
                        {"ok":True,"data":{}}, {"ok":True,"data":[]}):
            c.receipt=receipt
            self.assertFalse(adapter.send(base).ok)
        previous=len(c.writes)
        self.assertFalse(adapter.send(dict(base,programme_id="foreign")).ok)
        self.assertFalse(adapter.send(dict(base,body={1:"alias"})).ok)
        self.assertFalse(adapter.send(dict(base,body={"fixture_token":"sk-"+"test-"+"Z"*30})).ok)
        self.assertEqual(len(c.writes),previous)

    def test_direct_client_binding_and_error_text_not_echoed(self):
        envelope={"message_id":"report-1","body":{"fixture":1}}
        bad=RelayClient("https://fixture.invalid","p",http_post=lambda *_:(200,{},'{"message_id":"wrong","duplicate":false}'))
        self.assertFalse(bad.submit_report(envelope)["ok"])
        self.assertFalse(bad.submit_review(envelope)["ok"])
        self.assertFalse(bad.acknowledge_message("review-1")["ok"])
        def boom(*_):raise RuntimeError("fixture-private-token-not-for-echo")
        c=RelayClient("https://fixture.invalid","p",http_get=boom)
        out=c.get_pending_review()
        self.assertEqual(out["error"],"TRANSPORT_ERROR")
        self.assertNotIn("fixture-private-token-not-for-echo",str(out))


if __name__=="__main__":
    unittest.main()
