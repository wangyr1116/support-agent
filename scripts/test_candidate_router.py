import unittest
from unittest.mock import Mock
from scripts.candidate_router import recommend


class TestRouter(unittest.TestCase):
    rows = [dict(refund_id="secret-A1234", amount_minor=3000),
            dict(refund_id="secret-B1234", amount_minor=3000),
            dict(refund_id="secret-C4321", amount_minor=2000)]

    def test_local(self):
        model = Mock()
        for text, expected in [("尾号4321",3), ("20元",3), ("最新那笔",1),
                               ("30元",None), ("尾号1234",None), ("可能是30元",None),
                               ("最新那笔20元",None), ("两笔30元",None),
                               ("不是30元",None), ("手机号13800138000后申请",None)]:
            self.assertEqual(recommend(text,self.rows,model)[0],expected,text)
        model.assert_not_called()

    def test_complex(self):
        for text, index in [("两笔30元里后申请的那笔",1), ("两笔30元里先申请的那笔",2),
                            ("不是最新那笔，是最早那笔",3), ("两笔30元里隔了一会才申请的那笔",1), ("不是30元，是20元",3)]:
            model = Mock(return_value={"index":index})
            self.assertEqual(recommend(text,self.rows,model),(index,"model"))
            model.assert_called_once()
            self.assertNotIn("secret",str(model.call_args))

    def test_reject(self):
        for value in [True, 0, -1, 4, "1", 3, 2, None]:
            self.assertIsNone(recommend("两笔30元里后申请的那笔",self.rows,
                                         Mock(return_value={"index":value}))[0])
        for model in [None,Mock(side_effect=TimeoutError)]:
            self.assertIsNone(recommend("两笔30元里后申请的那笔",self.rows,model)[0])
