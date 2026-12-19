from dataclasses import replace
import json
from pathlib import Path
import sys
import tempfile
import unittest
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'src'))
from engine import Asset,Settings,SynthesisError,synthesize
from pool import PoolEntry,save_pool_recipe,load_pool_recipe,choose_sample


class MultiRegionTests(unittest.TestCase):
    def setUp(self):
        self.base=Image.new('L',(240,200),180)
        self.asset=Asset(Image.new('L',(12,12),40),Image.new('L',(12,12),255),190,{})
        self.regions=((.05,.1,.3,.4),(.7,.6,.95,.9))
        self.settings=Settings(scale_min=1,scale_max=1,rotation=0,feather=0,rois=self.regions)

    def test_no_placement_in_gap_and_both_boxes_used(self):
        used=set()
        for seed in range(20):
            output,mask,record=synthesize(self.base,self.asset,self.settings,seed)
            box=record['allowed_roi_xyxy'];l,t,r,b=record['placement_xyxy']
            self.assertTrue(box[0]<=l<r<=box[2] and box[1]<=t<b<=box[3])
            used.add(record['selected_roi_index'])
            changed=np.asarray(output)!=np.asarray(self.base)
            np.testing.assert_array_equal(changed,np.asarray(mask)>0)
            self.assertEqual(output.tobytes(),synthesize(self.base,self.asset,self.settings,seed)[0].tobytes())
        self.assertEqual(used,{0,1})

    def test_too_small_box_skipped_and_all_small_rejected(self):
        settings=replace(self.settings,rois=((0,0,.01,.01),self.regions[1]))
        self.assertEqual(synthesize(self.base,self.asset,settings,2)[2]['selected_roi_index'],1)
        with self.assertRaisesRegex(SynthesisError,'所有允许范围'):
            synthesize(self.base,self.asset,replace(settings,rois=((0,0,.01,.01),)),2)

    def test_donor_range_and_scale_are_independent(self):
        # Before 7.21.0 one seed drove the donor shuffle, the range shuffle and the scale draw, so two donors
        # with two ranges each only produced (A,0) and (B,1), and each donor missed a quarter of the scales.
        b=Asset(Image.new('L',(12,12),90),Image.new('L',(12,12),255),190,{})
        entries=[PoolEntry('a','A',self.asset,self.regions[0],self.regions),PoolEntry('b','B',b,self.regions[0],self.regions)]
        settings=Settings(scale_min=.5,scale_max=1.5,rotation=0,feather=0)
        pairs={};quarters={'a':[0]*4,'b':[0]*4}
        for seed in range(600):
            record=choose_sample(self.base,entries,settings,seed)[2]
            key=(record['pool_entry_id'],record['selected_roi_index']);pairs[key]=pairs.get(key,0)+1
            quarters[record['pool_entry_id']][min(3,int((record['scale']-.5)*4))]+=1
        self.assertEqual(set(pairs),{('a',0),('a',1),('b',0),('b',1)})
        self.assertTrue(all(count>=90 for count in pairs.values()),pairs)  # 150 expected each.
        self.assertTrue(all(count>=30 for counts in quarters.values() for count in counts),quarters)  # 75 expected.
        # The placement stream is unchanged: one asset in one range gives the same result as 7.20.0.
        record=synthesize(self.base,self.asset,replace(settings,roi=self.regions[0]),7)[2]
        self.assertEqual(record['placement_xyxy'],[16,54,26,64])
        self.assertAlmostEqual(record['scale'],0.823833,places=6)

    def test_pool_recipe_keeps_per_donor_boxes(self):
        entry=PoolEntry('test','TEST_ONLY',self.asset,self.regions[0],self.regions)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'recipe.json'
            save_pool_recipe(path,[entry],self.settings,[])
            loaded,settings,_,_=load_pool_recipe(path)
            self.assertEqual(loaded[0].rois,self.regions)
            _,_,record=choose_sample(self.base,loaded,settings,3)
            self.assertEqual(record['source_rois_normalized'],[list(r) for r in self.regions])
        for regions in ([(0,0,1,1)]*65,[(0,0,2,1)],[(0,0,float('nan'),1)]):
            with self.assertRaises(SynthesisError):
                replace(self.settings,rois=regions).validate()
