import json
import os
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

from kafka import KafkaConsumer, KafkaProducer


def _json_serializer(value: Dict[str, Any]) -> bytes:
    return json.dumps(value).encode("utf-8")


def _json_deserializer(value: bytes) -> Dict[str, Any]:
    return json.loads(value.decode("utf-8"))


class KafkaAppRuntime:
    """Per-task Kafka request/reply runtime for orchestration<->agent<->tool communication."""

    def __init__(
        self,
        *,
        app_id: str,
        kafka_broker: str = "localhost:9092",
        logical_instance_id: str = "default",
        physical_instance_id: int = 1,
        task_id: str = "",
        request_timeout_s: float = 15.0,
    ):
        self.app_id = app_id
        self.kafka_broker = kafka_broker
        self.logical_instance_id = logical_instance_id or "default"
        self.physical_instance_id = int(physical_instance_id or 1)
        self.task_id = task_id or str(uuid.uuid4())
        self.request_timeout_s = request_timeout_s

        topic_prefix = (
            f"app.{self.app_id}.li.{self.logical_instance_id}.pi.{self.physical_instance_id}.task.{self.task_id}"
        )
        self.topics = {
            "oa_req": f"{topic_prefix}.orchestrator.agent.req",
            "oa_res": f"{topic_prefix}.orchestrator.agent.res",
            "ot_req": f"{topic_prefix}.orchestrator.tool.req",
            "ot_res": f"{topic_prefix}.orchestrator.tool.res",
            "at_req": f"{topic_prefix}.agent.tool.req",
            "at_res": f"{topic_prefix}.agent.tool.res",
        }

        self._agent_handlers: Dict[str, Callable[[Any], Any]] = {}
        self._tool_handlers: Dict[str, Callable[[Any], Any]] = {}
        self._listener_thread: Optional[threading.Thread] = None
        self._running = False

        self._producer = KafkaProducer(
            bootstrap_servers=self.kafka_broker,
            value_serializer=_json_serializer,
        )

    @classmethod
    def from_env(cls, app_id: str):
        return cls(
            app_id=app_id,
            kafka_broker=os.environ.get("KAFKA_BROKER", "localhost:9092"),
            logical_instance_id=os.environ.get("LOGICAL_INSTANCE_ID", "default"),
            physical_instance_id=int(os.environ.get("PHYSICAL_INSTANCE_ID", "1")),
            task_id=os.environ.get("TASK_ID", ""),
        )

    def register_agent_handler(self, name: str, handler: Callable[[Any], Any]):
        self._agent_handlers[name] = handler

    def register_tool_handler(self, name: str, handler: Callable[[Any], Any]):
        self._tool_handlers[name] = handler

    def start(self):
        if self._running:
            return
        self._running = True
        self._listener_thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._listener_thread.start()

    def stop(self):
        self._running = False

    def _listen_loop(self):
        consumer = KafkaConsumer(
            self.topics["oa_req"],
            self.topics["ot_req"],
            self.topics["at_req"],
            bootstrap_servers=self.kafka_broker,
            value_deserializer=_json_deserializer,
            # Use earliest so requests produced during listener startup are not missed.
            auto_offset_reset="earliest",
            group_id=f"{self.app_id}-{self.task_id}-runtime-listener",
        )

        for message in consumer:
            if not self._running:
                break

            payload = message.value
            msg_type = payload.get("type")
            name = payload.get("name")
            correlation_id = payload.get("correlation_id")
            body = payload.get("payload")

            try:
                if msg_type == "agent_call":
                    handler = self._agent_handlers[name]
                    result = handler(body)
                    response_topic = self.topics["oa_res"]
                elif msg_type in {"orchestrator_tool_call", "agent_tool_call"}:
                    handler = self._tool_handlers[name]
                    result = handler(body)
                    response_topic = self.topics["ot_res"] if msg_type == "orchestrator_tool_call" else self.topics["at_res"]
                else:
                    raise ValueError(f"Unsupported message type: {msg_type}")

                response = {
                    "correlation_id": correlation_id,
                    "status": "ok",
                    "result": result,
                }
            except Exception as exc:  # pragma: no cover - runtime safety
                response = {
                    "correlation_id": correlation_id,
                    "status": "error",
                    "error": str(exc),
                }

            self._producer.send(response_topic, response)
            self._producer.flush()

    def _request_reply(self, request_topic: str, response_topic: str, message: Dict[str, Any]):
        correlation_id = str(uuid.uuid4())
        message["correlation_id"] = correlation_id

        consumer = KafkaConsumer(
            response_topic,
            bootstrap_servers=self.kafka_broker,
            value_deserializer=_json_deserializer,
            auto_offset_reset="earliest",
            group_id=f"{self.app_id}-{self.task_id}-{correlation_id}",
            consumer_timeout_ms=500,
        )

        self._producer.send(request_topic, message)
        self._producer.flush()

        deadline = time.time() + self.request_timeout_s
        while time.time() < deadline:
            for received in consumer:
                body = received.value
                if body.get("correlation_id") != correlation_id:
                    continue
                if body.get("status") == "error":
                    raise RuntimeError(body.get("error", "unknown error"))
                consumer.close()
                return body.get("result")

        consumer.close()

        raise TimeoutError(f"Timeout waiting for response on topic {response_topic}")

    def orchestration_call_agent(self, agent_name: str, payload: Any):
        return self._request_reply(
            self.topics["oa_req"],
            self.topics["oa_res"],
            {"type": "agent_call", "name": agent_name, "payload": payload},
        )

    def orchestration_call_tool(self, tool_name: str, payload: Any):
        return self._request_reply(
            self.topics["ot_req"],
            self.topics["ot_res"],
            {"type": "orchestrator_tool_call", "name": tool_name, "payload": payload},
        )

    def agent_call_tool(self, tool_name: str, payload: Any):
        return self._request_reply(
            self.topics["at_req"],
            self.topics["at_res"],
            {"type": "agent_tool_call", "name": tool_name, "payload": payload},
        )
