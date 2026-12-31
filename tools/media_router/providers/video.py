"""fal image-to-video through the queue API."""

from __future__ import annotations

import base64

from media_router.providers import Job, Operation, Provider, Result, TaskFailed, Ambiguous, get_json, run_task


class FalVideo(Provider):
    name = "fal"
    key_env = "FAL_KEY"
    base_url = "https://queue.fal.run"
    operations = {"image-to-video": Operation("video", ".mp4", (1, 2_500), references=1)}

    def params(self, operation, model):
        return {"duration": (("5", "10"), "5"), "generate_audio": (("false", "true"), "false")}

    def execute(self, job: Job) -> Result:
        media_type, image = job.references[0]
        params = job.plan["params"]
        # "No-Retry" stops the vendor's queue from re-running a failed request on its own.
        headers = {"Authorization": f"Key {job.key}", "X-Fal-No-Retry": "1"}
        requests = f"{job.base_url}/{'/'.join(job.plan['model'].split('/')[:2])}/requests"
        task_id, state = run_task(
            job,
            create_url=f"{job.base_url}/{job.plan['model']}",
            headers=headers,
            body={
                "prompt": job.prompt,
                "start_image_url": f"data:{media_type};base64,{base64.b64encode(image).decode()}",
                "duration": params["duration"],
                "generate_audio": params["generate_audio"] == "true",
            },
            id_field="request_id",
            poll_url=lambda tid: f"{requests}/{tid}/status",
            finished=lambda s: s.get("status") == "COMPLETED",
        )
        if state.get("error"):
            raise TaskFailed(f"task {task_id} failed: {str(state['error'])[:300]}", None)
        for _ in range(3):
            reply = get_json(f"{requests}/{task_id}", headers)
            if reply is not None:
                break
            job.sleep(job.poll_interval)
        try:
            return Result(url=str(reply["video"]["url"]))
        except (KeyError, TypeError) as exc:
            raise Ambiguous(f"task {task_id} finished without a readable video URL") from exc
