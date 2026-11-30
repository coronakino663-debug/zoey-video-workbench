import unittest
from review_engine import face_evidence as evidence


class FaceEvidenceTest(unittest.TestCase):
    def test_chart_false_positive_does_not_become_a_mask(self):
        face=[.65,.25,.12,.14];chart=[.2,.35,.05,.04]
        frames=[[face,chart] for _ in range(12)]
        high=[[face] if i in (4,5) else [] for i in range(12)]
        accepted=evidence.verified(frames,high,[],20)
        self.assertTrue(all(row=={0} for row in accepted))

    def test_single_high_frame_and_detector_hold_are_not_evidence(self):
        box=[.2,.3,.1,.1];frames=[[box] for _ in range(10)]
        self.assertEqual(evidence.verified(frames,[[box]]+[[]]*9,[],20),[set() for _ in frames])

    def test_real_guest_low_confidence_frames_remain_covered_near_high_observations(self):
        frames=[[[.1+i*.002,.2,.08,.1]] for i in range(30)]
        high=[faces if i in (13,14) else [] for i,faces in enumerate(frames)]
        accepted=evidence.verified(frames,high,[],20)
        self.assertEqual([i for i,row in enumerate(accepted) if row],list(range(1,27)))

    def test_no_propagation_across_cut_or_missing_detection(self):
        b=[.1,.2,.1,.1];frames=[[b] for _ in range(12)];frames[8]=[]
        high=[[b] if i in (4,5) else [] for i in range(12)]
        self.assertEqual([i for i,row in enumerate(evidence.verified(frames,high,[3],20)) if row],list(range(3,8)))

    def test_overlapping_faces_do_not_transfer_a_seed(self):
        a=[.1,.2,.1,.1];b=[.11,.2,.1,.1]
        frames=[[a],[a],[a,b],[a]];high=[[a],[a],[],[]]
        self.assertEqual(evidence.verified(frames,high,[],20),[{0},{0},set(),set()])


if __name__=='__main__':unittest.main()
