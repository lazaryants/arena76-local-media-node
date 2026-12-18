import unittest

from destinations import validate
from destination_worker import choose_audio_mode, pipeline_description


class AudioTests(unittest.TestCase):
    def test_optional_audio_mode_validated(self):
        old={"name":"VK","camera":1,"url":"rtmp://example.org/live/test"}
        self.assertEqual(validate(old),old)
        for mode in ("auto","source","silent","none"):
            self.assertEqual(validate({**old,"audio_mode":mode})["audio_mode"],mode)
        for bad in ("arbitrary",None,True,["auto"],""):
            with self.assertRaises(ValueError):
                validate({**old,"audio_mode":bad})

    def test_auto_selects_aac_or_silence(self):
        for aac in ("MPEG-4 Audio","MPEG-4 Audio (AAC)","AAC"):
            item={"ready":True,"tracks":["H264",aac]}
            self.assertEqual(choose_audio_mode("auto",item),"source")
            self.assertEqual(choose_audio_mode("source",item),"source")
        for tracks in (["H264"],["H264","Opus"]):
            item={"ready":True,"tracks":tracks}
            self.assertEqual(choose_audio_mode("auto",item),"silent")
            with self.assertRaisesRegex(RuntimeError,"Source AAC unavailable"):
                choose_audio_mode("source",item)

    def test_unknown_source_is_not_mistaken_for_no_audio(self):
        for item in (None,{},{"ready":False,"tracks":["H264"]},
                     {"ready":True,"tracks":[]},{"ready":True,"tracks":["AAC"]},
                     {"ready":True,"tracks":[{}]}):
            with self.assertRaises(RuntimeError):
                choose_audio_mode("auto",item)
        self.assertEqual(choose_audio_mode("silent"),"silent")
        self.assertEqual(choose_audio_mode("none"),"none")

    def test_pipeline_has_only_one_audio_branch_and_copies_video(self):
        for mode in ("source","silent","none"):
            pipeline=pipeline_description(mode)
            self.assertIn("rtph264depay ! h264parse",pipeline)
            self.assertNotIn("nvh264enc",pipeline)
            self.assertEqual("rtpmp4gdepay" in pipeline,mode=="source")
            self.assertEqual("avenc_aac" in pipeline,mode=="silent")
            self.assertEqual("wave=silence" in pipeline,mode=="silent")
        with self.assertRaises(ValueError):
            pipeline_description("auto")
