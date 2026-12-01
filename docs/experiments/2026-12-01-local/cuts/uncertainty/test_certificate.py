from itertools import combinations_with_replacement, product
import unittest

from certificate import certify


def direct(seen,ego,goals,hmax,rule):
    # Enumerate ordered hidden car labels and all destination lane tuples.
    # Independently enforce tail capacities without calling profiles or a solver.
    rows = [ego]+[j for j,n in enumerate(seen) for _ in range(n-int(j==ego))]
    families=[]
    for h in range(hmax+1):
        for hidden in product(range(len(seen)),repeat=h):
            start = rows+list(hidden)
            q,r=divmod(len(start),len(goals))
            best=None
            choices=set()
            for dest in product(goals,repeat=len(start)):
                nums=tuple(dest.count(j) for j in goals)
                if rule=='fixed' and nums!=tuple(q+int(i<r) for i in range(len(goals))):
                    continue
                if rule=='free' and max(nums)-min(nums)>1:
                    continue
                ds=[abs(a-b) for a,b in zip(start,dest)]
                cost=sum(ds),max(ds),sum(x>=2 for x in ds)
                if best is None or cost<best:
                    best=cost
                    choices.clear()
                if cost==best:
                    choices.add((dest[0]>ego)-(dest[0]<ego))
            families.append(choices)
    common=set.intersection(*families)
    possible=set.union(*families)
    return tuple(sorted(common)),tuple(sorted(possible)),next(iter(possible)) if len(possible)==1 else None


class CompleteWorlds(unittest.TestCase):
    def test_ordered_exhaustion(self):
        n=0
        for size in (1,2,3):
            for lanes in combinations_with_replacement(range(3),size):
                seen=tuple(lanes.count(k) for k in range(3))
                for ego in set(lanes):
                    for goals in ((0,1),(0,2,1)):
                        for mode in ('fixed','free'):
                            for h in (0,1,2):
                                cert=certify(seen,ego,goals,h,mode=mode)
                                self.assertEqual((cert.common,cert.possible,cert.forced),
                                                 direct(seen,ego,goals,h,mode))
                                n+=1
        print('independent exhaustive certificate comparisons',n)

    def test_unbounded_and_conflict(self):
        self.assertIsNone(certify((1,1,1),1,(0,2,1),None).common)
        cert=certify((1,1,1),1,(0,2,1),3)
        self.assertEqual(cert.common,())
        self.assertIsNone(cert.forced)

    def test_different_destinations_can_share_one_direction(self):
        cert=certify((0,0,1),2,(0,1),4)
        self.assertEqual(cert.forced,-1)
        self.assertEqual(cert.common,(-1,))


if __name__=='__main__':
    unittest.main()
