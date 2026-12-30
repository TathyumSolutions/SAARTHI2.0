#import queue

#class StepStreamManager:
#    def __init__(self):
#        # Dictionary storing a list of active queues for each session_id
#        self.session_queues = {}

#    def listen(self, session_id):
#        """Called by the SSE route to start listening for updates on a session"""
#        q = queue.Queue()
#        session_id = str(session_id)
#        if session_id not in self.session_queues:
#            self.session_queues[session_id] = []
#        self.session_queues[session_id].append(q)
#        return q

#    def stop_listening(self, session_id, q):
#        """Cleans up the queue from memory when the browser disconnects"""
#        session_id = str(session_id)
#        if session_id in self.session_queues:
#            if q in self.session_queues[session_id]:
#                self.session_queues[session_id].remove(q)
#            if not self.session_queues[session_id]:
#                del self.session_queues[session_id]

#    def push_step(self, session_id, step_text, is_sql):
#        """Called inside your RAG/SQL code to stream a step to the frontend"""
#        session_id = str(session_id)
#        if session_id in self.session_queues:
#            for q in self.session_queues[session_id]:
#                q.put({"step": step_text, "is_sql": is_sql})

# Global single instance to share across your app modules
#stream_manager = StepStreamManager()


import json
import os
import queue
import threading
import uuid
import weakref

# ------------------------------------------------------------------
# Delivery between server processes
# ------------------------------------------------------------------
# With several gunicorn workers, the browser's step stream (/stream_steps)
# and the question (/message) can be served by different processes. Every
# step is therefore delivered to every manager in this process at once,
# and - when REDIS_URL is set - also published on a Redis channel that
# every other process listens to, so their listeners get it too. Without
# Redis (or if it can't be reached) it works as before, within one process.

STEPS_CHANNEL = "saarthi:chain_of_thought"
_PROCESS_TOKEN = uuid.uuid4().hex          # marks this process's own messages
_local_managers = weakref.WeakSet()
_bus_lock = threading.Lock()
_bus = {"pid": None, "client": None}


def _redis_url():
    if os.getenv("SAARTHI_STEPS_BUS", "").strip().lower() == "local":
        return None
    return (os.getenv("STEPS_REDIS_URL") or os.getenv("REDIS_URL") or "").strip() or None


def _deliver_locally(kind, session_id, payload):
    for manager in list(_local_managers):
        manager._receive(kind, session_id, payload)


def _listen_forever(pubsub):
    for message in pubsub.listen():
        if message.get("type") != "message":
            continue
        try:
            data = json.loads(message["data"])
        except (TypeError, ValueError):
            continue
        if data.get("from") == _PROCESS_TOKEN:
            continue  # already delivered in this process
        _deliver_locally(data.get("kind"), data.get("session"), data.get("payload"))


def _redis_client():
    """This process's Redis connection (and its listener thread), started on
    first use - after a gunicorn fork, never before it."""
    url = _redis_url()
    if not url:
        return None
    pid = os.getpid()
    with _bus_lock:
        if _bus["pid"] == pid:
            return _bus["client"]
        _bus["pid"], _bus["client"] = pid, None
        try:
            import redis
            client = redis.Redis.from_url(url, socket_connect_timeout=2)
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(STEPS_CHANNEL)
            threading.Thread(target=_listen_forever, args=(pubsub,), daemon=True,
                             name="steps-bus").start()
            _bus["client"] = client
        except Exception as e:
            print(f"⚠️ [Steps] Redis not reachable at {url} ({e}); live steps stay within this process.")
        return _bus["client"]


def _broadcast(kind, session_id, payload=None):
    _deliver_locally(kind, session_id, payload)
    client = _redis_client()
    if client is None:
        return
    try:
        client.publish(STEPS_CHANNEL, json.dumps(
            {"from": _PROCESS_TOKEN, "kind": kind, "session": session_id, "payload": payload}, default=str))
    except Exception as e:
        print(f"⚠️ [Steps] Could not publish a step to Redis: {e}")


class StepStreamManager:
    # Sessions whose steps are kept for a late listener; older ones are
    # dropped so processes that never serve that browser don't grow forever.
    MAX_SESSIONS_KEPT = 500

    def __init__(self):
        _local_managers.add(self)
        _redis_client()  # start listening, so steps from other processes arrive
        # Dictionary storing active listener queues for each session_id
        self.session_queues = {}
        # Buffer to store step history so late connections don't miss steps
        self.session_history = {}
        # How many independent tracks (router tool calls) are still expected
        # to report "DONE" for the current question - see begin_tracks().
        self.pending_tracks = {}
        # DONE slots held open by the guardrails layer - see reserve_slot().
        self.reserved_slots = {}

    def start_new_query(self, session_id):
        """Call this at the start of every new question, so old steps don't leak into the new answer."""
        session_id = str(session_id)
        self.pending_tracks[session_id] = 1
        self.reserved_slots[session_id] = 0
        _broadcast("reset", session_id)

    def reserve_slot(self, session_id):
        """Keeps the stream open for one extra "DONE" after the answer
        pipeline's own - used by the guardrails layer so its "Safety
        Checks" step (which runs after the pipeline finishes) still reaches
        the browser. The reservation survives begin_tracks()."""
        session_id = str(session_id)
        self.reserved_slots[session_id] = self.reserved_slots.get(session_id, 0) + 1
        self.pending_tracks[session_id] = self.pending_tracks.get(session_id, 1) + 1

    def cancel_reservation(self, session_id):
        """Undoes reserve_slot() when the pipeline never ran (its own DONE
        will never arrive)."""
        session_id = str(session_id)
        if self.reserved_slots.get(session_id, 0) > 0:
            self.reserved_slots[session_id] -= 1
            self.pending_tracks[session_id] = max(1, self.pending_tracks.get(session_id, 1) - 1)

    def expect_more(self, session_id, count=1):
        """One more full pipeline run is about to push its own DONE(s)
        (e.g. a guardrail-triggered regeneration)."""
        session_id = str(session_id)
        self.pending_tracks[session_id] = self.pending_tracks.get(session_id, 0) + int(count)

    def clear(self, session_id):
        """Drops a session's buffered steps. For runs nobody listens to
        (scheduled alert/subscription replays), whose steps would otherwise
        sit in session_history forever."""
        session_id = str(session_id)
        self.session_history.pop(session_id, None)
        self.pending_tracks.pop(session_id, None)
        self.reserved_slots.pop(session_id, None)

    def begin_tracks(self, session_id, count):
        """Call this once a question has been split into `count` independent
        tracks (e.g. router tool calls dispatched in parallel), so a single
        track finishing early doesn't end the whole Chain of Thought stream
        while the others are still mid-flight. Each track still pushes its
        own "DONE" the way it always has - only the last one actually
        reaches the frontend; earlier ones are swallowed by push_step."""
        session_id = str(session_id)
        self.pending_tracks[session_id] = max(1, int(count)) + self.reserved_slots.get(session_id, 0)

    def listen(self, session_id):
        """Called by the SSE route to start listening for updates on a session"""
        session_id = str(session_id)
        q = queue.Queue()
        
        if session_id not in self.session_queues:
            self.session_queues[session_id] = []
        self.session_queues[session_id].append(q)

        # If steps were generated before the browser connected, flush them out immediately
        if session_id in self.session_history:
            for past_step in self.session_history[session_id]:
                q.put(past_step)

        return q

    def stop_listening(self, session_id, q):
        """Cleans up the queue from memory when the browser disconnects"""
        session_id = str(session_id)
        if session_id in self.session_queues:
            if q in self.session_queues[session_id]:
                self.session_queues[session_id].remove(q)
            if not self.session_queues[session_id]:
                del self.session_queues[session_id]
                # Clear history once the session completes and disconnects
                if session_id in self.session_history:
                    del self.session_history[session_id]

    #def push_step(self, session_id, step_text, is_sql):
    #    """Called inside your RAG/SQL code to stream a step to the frontend"""
    #    session_id = str(session_id)
    #    payload = {"step": step_text, "is_sql": is_sql}
        
        # Save to history buffer first
    #    if session_id not in self.session_history:
    #        self.session_history[session_id] = []
    #    self.session_history[session_id].append(payload)

        # Stream real-time to active listeners
    #    if session_id in self.session_queues:
    #        for q in self.session_queues[session_id]:
    #            q.put(payload)

    def push_step(self, session_id, step_data, is_sql=False):

        session_id = str(session_id)

        # Multiple tracks can be running this question concurrently (see
        # begin_tracks). Each one calls push_step(..., "DONE", ...) on its
        # own completion, but the Chain of Thought is only actually done
        # once every expected track has reported in - otherwise the first
        # track to finish would close the SSE stream and freeze every
        # other track's in-flight steps at "Processing..." forever.
        if step_data == "DONE":
            remaining = self.pending_tracks.get(session_id, 1) - 1
            self.pending_tracks[session_id] = remaining
            if remaining > 0:
                return

        payload = {
            "step": step_data,
            "is_sql": is_sql
        }
        _broadcast("step", session_id, payload)

    def _receive(self, kind, session_id, payload):
        """A step (or a new question's reset) from this or another process."""
        session_id = str(session_id)
        if kind == "reset":
            self.session_history[session_id] = []
            return
        if kind != "step":
            return
        if session_id not in self.session_history:
            if len(self.session_history) >= self.MAX_SESSIONS_KEPT:
                for old in [sid for sid in self.session_history if sid not in self.session_queues][:50]:
                    del self.session_history[old]
            self.session_history[session_id] = []
        self.session_history[session_id].append(payload)
        for q in list(self.session_queues.get(session_id, [])):
            q.put(payload)


# Global single instance to share across your app modules
stream_manager = StepStreamManager()
