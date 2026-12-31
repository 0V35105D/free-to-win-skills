"""Meshy API v2, mesh first: generation never buys a texture; retexture needs a finished mesh."""

from __future__ import annotations

import base64

from media_router.prices import MESHY_CREDIT
from media_router.providers import Ambiguous, Job, Operation, Provider, Result, TaskFailed, run_task

POLYCOUNT = [str(n) for n in range(100, 30_001)]


class MeshyV2(Provider):
    name = "meshy"
    key_env = "MESHY_API_KEY"
    base_url = "https://api.meshy.ai/openapi/v2"
    operations = {
        "text-to-3d": Operation("mesh", ".glb", (1, 800)),
        "image-to-3d": Operation("mesh", ".glb", (0, 0), references=1),
        "retexture": Operation("texture", ".glb", (1, 800), needs_mesh=True),
    }

    def params(self, operation, model):
        if operation == "retexture":
            return {"texture_resolution": (("2k", "4k", "8k"), "2k"), "enable_pbr": (("true", "false"), "true")}
        return {"target_polycount": (POLYCOUNT, "15000")} if model == "meshy-t2.5" else {}

    def execute(self, job: Job) -> Result:
        plan, params = job.plan, job.plan["params"]
        if plan["operation"] == "retexture":
            body = {
                "input_task_id": plan["mesh"]["task_id"],
                "texture_model": plan["model"],
                "texture_prompt": job.prompt,
                "texture_resolution": params["texture_resolution"],
                "enable_pbr": params["enable_pbr"] == "true",
            }
        else:
            body = {"ai_model": plan["model"], "should_texture": False}
            if "target_polycount" in params:
                body["target_polycount"] = int(params["target_polycount"])
            if plan["operation"] == "text-to-3d":
                body["prompt"] = job.prompt
            else:
                media_type, image = job.references[0]
                body["image_url"] = f"data:{media_type};base64,{base64.b64encode(image).decode()}"
        body["target_formats"] = ["glb"]
        task_id, task = run_task(
            job,
            create_url=f"{job.base_url}/{plan['operation']}",
            headers={"Authorization": f"Bearer {job.key}"},
            body=body,
            id_field="id",
            poll_url=lambda tid: f"{job.base_url}/tasks/{tid}",
            finished=lambda t: t.get("status") in ("SUCCEEDED", "FAILED", "CANCELED"),
        )
        credits = task.get("consumed_credits")
        charged = credits * MESHY_CREDIT if type(credits) is int and credits >= 0 else None
        if task["status"] != "SUCCEEDED":
            raise TaskFailed(f"task {task_id} {task['status']}: {str(task.get('task_error'))[:300]}", charged)
        try:
            return Result(charged=charged, url=str(task["output"]["model_urls"]["glb"]))
        except (KeyError, TypeError) as exc:
            raise Ambiguous(f"task {task_id} succeeded without a GLB URL") from exc
