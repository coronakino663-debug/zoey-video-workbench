import unittest
from review_engine import diagram_layout as layout

class DiagramLayoutTests(unittest.TestCase):
    def test_long_result_is_readable_without_changing_words_or_timing(self):
        p={'diagramRevision':layout.REVISION}
        n={'cardX':360,'cardY':866,'beats':[(100,'空单'),(600,'割掉'),(1000,'行情会往上串')]}
        rows=list(layout.labels(p,n))
        self.assertEqual([r['at'] for r in rows],[100,600,1000])
        self.assertEqual([''.join(r['lines']) for r in rows],[w for _,w in n['beats']])
        self.assertEqual(rows[-1]['lines'],['行情会','往上串'])
        self.assertGreaterEqual(rows[-1]['size'],32)
        for row in rows:
            self.assertLess(max(row['ys'])+row['size']/2,988)
            self.assertLessEqual(max(len(s) for s in row['lines'])*row['size'],420/3-8)
        self.assertLess(n['cardY']+layout.dimensions(p)[1]/2,988)

    def test_historical_plan_keeps_single_line_dimensions(self):
        n={'cardX':360,'cardY':850,'beats':[(100,'行情会往上串'),(600,'割掉')]}
        self.assertEqual(layout.dimensions({}),(372,128))
        row=list(layout.labels({},n))[0]
        self.assertEqual(row['lines'],['行情会往上串'])
        self.assertEqual(row['ys'],[877])
