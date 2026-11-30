import unittest
from pipeline.review import revision, validate_edit, clip_ranges


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.card={'title':'测试','words':[{'id':str(i),'text':str(i),'source':'a.mov','start':i*.2,'end':(i+1)*.2,'ordinal':i} for i in range(4)]}

    def test_delete_only(self):
        for ids in (['1','0'],['0','0'],['invented'],[]):
            with self.assertRaises(ValueError):validate_edit(self.card,{'revision':revision(self.card),'title':'标题','keep_ids':ids})
        result=validate_edit(self.card,{'revision':revision(self.card),'title':'标题','keep_ids':['0','2','3']})
        self.assertEqual(len(clip_ranges(result['words'])),2)
        self.assertAlmostEqual(clip_ranges(result['words'])[0]['end'],.2)

    def test_stale_review(self):
        with self.assertRaises(ValueError):validate_edit(self.card,{'revision':'old','title':'标题','keep_ids':['0']})


if __name__=='__main__':unittest.main()
