"""A stand-in for `python -m sakshya_trail.ocr_worker` in tests: same protocol, no OCR engine.

A file name containing "crash" makes it exit at once when asked for PaddleOCR; "hang" makes it stop answering;
"noengine" answers that no engine could read; "timeonly" gets a chat with a date and time and no payment; anything
else gets the lines of a made-up payment receipt (UTR 435100000001, Rs 20,000), read by the engine asked for
(paddleocr or tesseract). It prints noise on stdout first, as engines do, to show that only protocol lines are taken
as answers. Started with --network-attempt, its answers say the engine tried to reach the network (refused), as the
real worker would. With FAKE_OCR_PID_FILE set, it writes its own process id there (to check it is stopped).
"""

import json
import os
import sys
import time

LINES = ["Payment Successful", "₹20,000", "Paid to", "SYNTHETIC HOLDER ONE", "holder1@okaxis", "UPI Transaction ID",
         "435100000001", "From: victim1@oksbi", "14 Nov 2026, 10:00 am"]

if os.environ.get("FAKE_OCR_PID_FILE"):
    with open(os.environ["FAKE_OCR_PID_FILE"], "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
ATTEMPTS = ["connect ('203.0.113.5', 443)"] if "--network-attempt" in sys.argv else []
print("engine log line that is not an answer", flush=True)
for line in sys.stdin:
    req = json.loads(line)
    if req.get("probe") == "network":
        reply = {"id": req["id"], "ok": True, "blocked": True}
    else:
        path = os.path.basename(req["path"]).lower()          # the name only: test folders carry test names
        engine = (req.get("engines") or ["paddleocr"])[0]
        if "crash" in path and engine == "paddleocr":
            os._exit(3)
        if "hang" in path:
            time.sleep(600)
        if "noengine" in path:
            reading = {"engine": None, "engine_model": None, "seconds": 0.0, "notes": [f"{engine}: could not load"],
                       "check": None, "result": {"text": "", "words": []}}
        else:
            texts = ["Okay sir, I will call you", "14 Nov 2026, 10:00 am"] if "timeonly" in path else LINES
            words = [{"text": t, "bbox": [10, 40 * i, 300, 40 * i + 30], "conf": 0.97} for i, t in enumerate(texts)]
            reading = {"engine": engine, "engine_model": f"fake {engine} 0.0", "seconds": 0.01, "notes": [],
                       "check": None, "result": {"text": "\n".join(texts), "words": words}}
        reply = {"id": req["id"], "ok": True, "reading": reading}
    reply.update(offline=True, network_attempts=ATTEMPTS)
    sys.stdout.write(json.dumps(reply) + "\n")
    sys.stdout.flush()
