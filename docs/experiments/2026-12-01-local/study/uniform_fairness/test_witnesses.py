import csv
from fractions import Fraction
from math import ceil,lcm
import unittest

from constructions import (HERE,SMALL_CONSTANT,blocks,dilate,extend,insert_one,
                           read_counterexample,remove_one,small_constant,verify,weighted_capacity)


class Integers(unittest.TestCase):
    def test_15_12_upper_lower(self):
        routes=read_counterexample()
        self.assertEqual(verify(routes,15,12,60),5)
        self.assertEqual(verify(routes*3,15,12,180),5)
        with (HERE/'routes_15_12.csv').open(encoding='utf8') as f:
            for route,row in zip(routes,csv.DictReader(f),strict=True):
                a,b,c=route
                self.assertEqual(a+c-2*b,int(row['crossings']))
        w=[0]*11+[1,1,2,3]
        cap=weighted_capacity(w,12,4)
        self.assertEqual(cap,[0,0,0,0,0,0,0,1,1,2,3,4])
        self.assertEqual(2*4*sum(w),56)
        self.assertEqual(5*sum(cap),55)

    def test_blocks_and_equal_ratio_structure(self):
        for n in (1,2,3,9):
            for q in (2,3,5):
                paths=blocks(q,n)
                self.assertEqual(verify(paths,q*n,n,q*n),(q-1)*n)
                if q==2:
                    self.assertTrue(all(i==j or k==j for i,j,k in paths))

    def test_base_extension_and_dilation(self):
        for m,n in SMALL_CONSTANT:
            base=small_constant(m,n)
            self.assertEqual(verify(base,m,n,lcm(m,n)),m-n)
            for _ in range(3):
                base=extend(base,m,n)
                m+=n
                self.assertEqual(verify(base,m,n,lcm(m,n)),m-n)
            self.assertEqual(verify(dilate(base,3),3*m,3*n,lcm(3*m,3*n)),3*(m-n))

    def test_insertion_and_removal(self):
        for n in (2,3,6,9):
            for q in (1,2,3,5):
                m=q*n+1
                b=verify(insert_one(q,n),m,n,lcm(m,n))
                self.assertLessEqual(b,m-n+1)
                if n%2==0:
                    self.assertEqual(b,m-n+1)
                if q>=3:
                    m=q*n-1
                    b=verify(remove_one(q,n),m,n,lcm(m,n))
                    self.assertLessEqual(b,m-n+1)
                    if n%2==0:
                        self.assertEqual(b,m-n+1)

    def test_increasing_gap_bound(self):
        for s in (6,12,60):
            m,n,d=4*s,3*s,s
            lower=Fraction(d*(2*m+2*n-3),3*(m-1))
            self.assertEqual(lower-d,Fraction(2*s*s,3*(4*s-1)))
            self.assertGreater(ceil(lower),d+1)


if __name__=='__main__':
    unittest.main()
