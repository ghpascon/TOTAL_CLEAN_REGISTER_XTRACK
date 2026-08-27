import asyncio

from app.services.rfid.controller import Controller


class FakeXtrack:
	def __init__(self, failing_epcs: set[str] | None = None):
		self.failing_epcs = failing_epcs or set()
		self.calls: list[str] = []
		self.register_calls: list[str] = []
		self.current_concurrency = 0
		self.max_concurrency = 0

	async def get_idcode_from_epc(self, epc: str):
		self.calls.append(epc)
		self.current_concurrency += 1
		self.max_concurrency = max(self.max_concurrency, self.current_concurrency)
		try:
			await asyncio.sleep(0.01)
			if epc in self.failing_epcs:
				return False, f'not-found:{epc}'
			return True, f'idcode:{epc}'
		finally:
			self.current_concurrency -= 1

	async def register_object(self, **payload):
		epc = payload.get('idecode2')
		self.register_calls.append(epc)
		return True, {'epc': epc}


class FakeTags:
	def __init__(self, tags: list[dict]):
		self._tags = tags

	def get_all(self):
		return self._tags


def build_controller(xtrack: FakeXtrack, check_for_idcode: bool = True) -> Controller:
	controller = Controller.__new__(Controller)
	controller.xtrack = xtrack
	controller.check_for_idcode = check_for_idcode
	controller._idcode_batch_size = 20
	controller._idcode_batch_window_seconds = 0.001
	controller._idcode_queue = asyncio.Queue()
	controller._idcode_worker_lock = asyncio.Lock()
	controller._idcode_update_lock = asyncio.Lock()
	controller._idcode_active_requests = 0
	controller._idcode_worker_task = None
	controller.tags = FakeTags([])
	controller.register_info = {}
	return controller


def test_idcode_lookup_processes_tags_in_batches_of_20():
	async def scenario():
		xtrack = FakeXtrack()
		controller = build_controller(xtrack)
		tags = [{'epc': f'epc-{index}'} for index in range(45)]

		for tag in tags:
			controller.enqueue_idcode_lookup(tag)

		await asyncio.wait_for(controller._idcode_queue.join(), timeout=5)
		if controller._idcode_worker_task is not None:
			await asyncio.wait_for(controller._idcode_worker_task, timeout=5)

		assert len(xtrack.calls) == 45
		assert xtrack.max_concurrency <= 20
		assert controller.is_idcode_lookup_running() is False
		assert all(tag['idcode'] == f"idcode:{tag['epc']}" for tag in tags)

	asyncio.run(scenario())


def test_save_tags_to_xtrack_skips_tags_with_idcode_and_keeps_batching():
	async def scenario():
		xtrack = FakeXtrack()
		controller = build_controller(xtrack)
		controller.tags = FakeTags(
			[
				{'epc': 'epc-1', 'idcode': None},
				{'epc': 'epc-2', 'idcode': 'existing-idcode'},
				{'epc': 'epc-3', 'idcode': None},
			]
		)

		success, message = await controller.save_tags_to_xtrack()

		assert success is True
		assert message == 'Tags salvas com sucesso no XTRACK'
		assert xtrack.register_calls == ['epc-1', 'epc-3']

	asyncio.run(scenario())


def test_idcode_lookup_keeps_batch_processing_after_failures():
	async def scenario():
		xtrack = FakeXtrack(failing_epcs={'epc-5'})
		controller = build_controller(xtrack)
		tags = [{'epc': f'epc-{index}'} for index in range(10)]

		for tag in tags:
			controller.enqueue_idcode_lookup(tag)

		await asyncio.wait_for(controller._idcode_queue.join(), timeout=5)
		if controller._idcode_worker_task is not None:
			await asyncio.wait_for(controller._idcode_worker_task, timeout=5)

		assert controller.is_idcode_lookup_running() is False
		assert tags[5]['idcode'] is None
		assert tags[4]['idcode'] == 'idcode:epc-4'
		assert tags[6]['idcode'] == 'idcode:epc-6'

	asyncio.run(scenario())


def test_on_new_tag_does_not_enqueue_lookup_when_check_for_idcode_disabled():
	async def scenario():
		xtrack = FakeXtrack()
		controller = build_controller(xtrack, check_for_idcode=False)
		tag = {'epc': 'epc-123'}

		controller.on_new_tag(name='reader-1', tag=tag)

		assert tag['idcode'] is None
		assert controller._idcode_queue.empty() is True
		assert xtrack.calls == []

	asyncio.run(scenario())


def test_save_tags_to_xtrack_does_not_skip_existing_idcode_when_check_disabled():
	async def scenario():
		xtrack = FakeXtrack()
		controller = build_controller(xtrack, check_for_idcode=False)
		controller.tags = FakeTags(
			[
				{'epc': 'epc-1', 'idcode': None},
				{'epc': 'epc-2', 'idcode': 'existing-idcode'},
				{'epc': 'epc-3', 'idcode': None},
			]
		)

		success, message = await controller.save_tags_to_xtrack()

		assert success is True
		assert message == 'Tags salvas com sucesso no XTRACK'
		assert xtrack.register_calls == ['epc-1', 'epc-2', 'epc-3']

	asyncio.run(scenario())
