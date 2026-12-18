import copy
import unittest
from pathlib import Path
from preflight import load_profile,validate_profile,topology_supported,deployment_plan

ROOT=Path(__file__).resolve().parent

class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile=load_profile(ROOT/"site-profile.example.json")

    def test_current_and_padel_topologies(self):
        self.assertTrue(topology_supported(self.profile))
        self.assertEqual(deployment_plan(self.profile)["video_mbps_one_destination"],33)
        self.assertEqual(len(deployment_plan(self.profile)["paths"]),16)
        padel=load_profile(ROOT/"site-profile.padel.example.json")
        self.assertFalse(topology_supported(padel))
        self.assertEqual(deployment_plan(padel)["cameras"],3)
        self.assertFalse(deployment_plan(padel)["installer_ready"])

    def test_duplicate_paths_ids_bad_network_and_secrets_rejected(self):
        for change in ("path","id","rate","network","secret"):
            p=copy.deepcopy(self.profile)
            if change=="path": p["cameras"][1]["path"]=p["cameras"][0]["path"]
            elif change=="id": p["cameras"][1]["id"]=1
            elif change=="rate": p["cameras"][0]["bitrate_kbps"]=3499
            elif change=="network": p["lan_ip"]="198.51.100.1"
            else: p["cameras"][0]["rtsp_url"]="rtsp://secret"
            with self.assertRaises(ValueError):
                validate_profile(p)
