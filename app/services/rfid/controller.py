"""
Docstring for app.services.rfid.controller
This module will be used for custom logic.
"""

from smartx_rfid.devices import DeviceManager
from smartx_rfid.utils import TagList
from smartx_rfid.dispatcher import EventDispatcher
from app.core import DISPATCHER_PATH, EXAMPLES_DISPATCHER_PATH
from .integration import Integration
import asyncio
from app.core import settings
import logging
from app.services.license import license_manager
from smartx_rfid.api.xtrack import ApiXtrack


class Controller:
	def __init__(self, devices: DeviceManager, tags: TagList, integration: Integration):
		self.tags = tags
		self.devices = devices
		self.integration = integration
		self._idcode_batch_size = settings.BATCH_SIZE
		self._idcode_batch_window_seconds = 0.05
		self._idcode_queue: asyncio.Queue[dict] = asyncio.Queue()
		self._idcode_worker_lock = asyncio.Lock()
		self._idcode_update_lock = asyncio.Lock()
		self._idcode_active_requests = 0
		self._idcode_worker_task: asyncio.Task | None = None
		self.dispatcher = EventDispatcher(
			dispatches_path=DISPATCHER_PATH,
			example_path=EXAMPLES_DISPATCHER_PATH,
		)
		self.check_for_idcode = (
			settings.CHECK_FOR_IDCODE
		)  # Flag to determine if we should check for idcode when a new tag is detected

		if not settings.XTRACK_URL:
			raise ValueError(
				'XTRACK_URL is not set in the configuration. Please set it to the XTRACK API URL.'
			)
		self.xtrack: ApiXtrack = ApiXtrack(
			base_url=settings.XTRACK_URL,
			api_key=settings.XTRACK_API_KEY,
		)
		self.register_info = None

	# [ EVENTS ]
	def on_event(self, device: dict, event_type: str, event_data):
		logging.info(f'[ EVENT ] {device.get("name")} - {event_type}: {event_data}')
		if not license_manager.validate_license():
			return
		asyncio.create_task(
			self.integration.on_event_integration(
				device=device, event_type=event_type, event_data=event_data
			)
		)
		asyncio.create_task(
			self.dispatcher.add_async(device=device, event_type=event_type, data=event_data)
		)

	# [ Reading Events ]
	def on_start(self, name: str):
		logging.info(f'[ START ] {name}')
		if not license_manager.validate_license():
			return
		self.tags.remove_tags_by_device(device=name)

	def on_stop(self, name: str):
		logging.info(f'[ STOP ] {name}')

	# [ Tag Events ]
	def on_new_tag(self, name: str, tag: dict):
		logging.info(f'[ TAG ] {name} - {tag}')
		if not self.check_for_idcode:
			tag['idcode'] = None
			return
		self.enqueue_idcode_lookup(tag=tag)
		# if not license_manager.validate_license():
		# 	return
		# asyncio.create_task(self.integration.on_tag_integration(tag=tag))
		# asyncio.create_task(self.dispatcher.add_async(name=name, event_type='tag', data=tag))

	def on_existing_tag(self, name: str, tag: dict):
		# if settings.ALWAYS_SEND:
		# 	if not license_manager.validate_license():
		# 		return
		# 	asyncio.create_task(self.integration.on_tag_integration(tag=tag))
		# 	asyncio.create_task(self.dispatcher.add_async(name=name, event_type='tag', data=tag))
		pass

	async def save_tags_to_xtrack(self):
		# verify if getting idcodes running
		if self.check_for_idcode and self.is_idcode_lookup_running():
			msg = 'Idcode lookup is still running. Please wait until it finishes.'
			logging.warning(msg)
			return False, msg

		# Collect EPCs
		tags = list(self.tags.get_all())
		if not tags:
			return False, 'No tags to register'

		ri = self.register_info or {}
		batch_size = self._idcode_batch_size
		failures = []
		skipped_count = 0

		for i in range(0, len(tags), batch_size):
			batch = tags[i : i + batch_size]
			pending_batch = []

			for tag in batch:
				if self.check_for_idcode and tag.get('idcode'):
					logging.info(
						'Skipping tag with EPC %s because it already has an idcode.',
						tag.get('epc'),
					)
					skipped_count += 1
					continue
				pending_batch.append(tag)

			if not pending_batch:
				continue

			# Use bulk register API in chunks of at most 200 items per request.
			BULK_CHUNK_SIZE = 200
			for j in range(0, len(pending_batch), BULK_CHUNK_SIZE):
				chunk = pending_batch[j : j + BULK_CHUNK_SIZE]

				objects_payload = [
					{
						'active': ri.get('active', True),
						'idcode': tag.get('epc'),
						'description': ri.get('product', ''),
						'quantity': 1,
						'itemmodel_idcode': ri.get('product', ''),
						'department_name': ri.get('department', ''),
						'condition_name': ri.get('condition', ''),
						'disposition_name': ri.get('disposition', ''),
						'location_name': ri.get('location', ''),
						'homelocation_name': ri.get('location', ''),
						'group_name': ri.get('location', ''),
						'costcenter_name': ri.get('cost_center', ''),
						'idecode2': tag.get('epc'),
					}
					for tag in chunk
				]

				try:
					result = await self.xtrack.register_objects_bulk(objects_payload)
				except Exception as exc:
					logging.error('Falha ao registrar lote no XTRACK: %s', exc)
					for tag in chunk:
						failures.append({'epc': tag.get('epc'), 'error': str(exc)})
					continue

				# Normalize possible return shapes into (success, response)
				if isinstance(result, tuple) and len(result) == 2:
					success, response = result
				else:
					# Try to interpret common response formats
					if result is True:
						success, response = True, None
					elif isinstance(result, dict) and result.get('success') is not None:
						success, response = result.get('success'), result
					else:
						success, response = bool(result), result

				if not success:
					logging.error('Falha ao registrar lote no XTRACK: %s', response)
					# If the API returned per-item responses, try to collect item-level failures
					if isinstance(response, list) and len(response) == len(chunk):
						for tag, item_res in zip(chunk, response):
							err = None
							if isinstance(item_res, dict):
								if not item_res.get('success', True):
									err = (
										item_res.get('error')
										or item_res.get('message')
										or str(item_res)
									)
							else:
								err = str(item_res)
							if err:
								failures.append({'epc': tag.get('epc'), 'error': err})
					else:
						for tag in chunk:
							failures.append({'epc': tag.get('epc'), 'error': response})
				else:
					# If response provides per-item results, check for item-level failures
					if isinstance(response, list) and len(response) == len(chunk):
						for tag, item_res in zip(chunk, response):
							if isinstance(item_res, dict) and not item_res.get('success', True):
								err = (
									item_res.get('error')
									or item_res.get('message')
									or str(item_res)
								)
								failures.append({'epc': tag.get('epc'), 'error': err})

		if failures:
			return False, {'failures': failures}
		if self.check_for_idcode and skipped_count == len(tags):
			return False, 'All tags already have idcode and were skipped'
		return True, 'Tags salvas com sucesso no XTRACK'

	def enqueue_idcode_lookup(self, tag: dict):
		if not self.check_for_idcode:
			tag['idcode'] = None
			return

		epc = tag.get('epc')
		if not epc:
			logging.warning('Skipping XTRACK idcode lookup for tag without EPC: %s', tag)
			tag['idcode'] = None
			return

		self._idcode_queue.put_nowait(tag)
		asyncio.create_task(self._ensure_idcode_worker())

	def is_idcode_lookup_running(self) -> bool:
		return not self._idcode_queue.empty() or self._idcode_active_requests > 0

	async def _ensure_idcode_worker(self):
		async with self._idcode_worker_lock:
			if self._idcode_worker_task is None or self._idcode_worker_task.done():
				self._idcode_worker_task = asyncio.create_task(self._idcode_worker_loop())

	async def _idcode_worker_loop(self):
		while True:
			if self._idcode_queue.empty():
				async with self._idcode_worker_lock:
					if self._idcode_queue.empty():
						self._idcode_worker_task = None
						return

			batch = await self._collect_idcode_batch()

			await self._process_idcode_batch(batch)

	async def _collect_idcode_batch(self) -> list[dict]:
		first_tag = await self._idcode_queue.get()
		batch = [first_tag]

		while len(batch) < self._idcode_batch_size:
			try:
				next_tag = await asyncio.wait_for(
					self._idcode_queue.get(), timeout=self._idcode_batch_window_seconds
				)
			except asyncio.TimeoutError:
				break
			batch.append(next_tag)

		return batch

	async def _process_idcode_batch(self, batch: list[dict]):
		logging.info('[ XTRACK ] Processing idcode batch with %s tags', len(batch))
		self._idcode_active_requests += len(batch)
		try:
			tasks = [asyncio.create_task(self.retrieve_idcode_from_epc(tag=tag)) for tag in batch]
			results = await asyncio.gather(*tasks, return_exceptions=True)

			for tag, result in zip(batch, results):
				epc = tag.get('epc')
				if isinstance(result, Exception):
					logging.error(
						'Unexpected error while retrieving idcode for EPC %s: %s',
						epc,
						result,
						exc_info=(type(result), result, result.__traceback__),
					)
					async with self._idcode_update_lock:
						tag['idcode'] = None
				else:
					lookup_success, payload = result
					if not lookup_success:
						logging.warning('Failed to retrieve idcode for EPC %s: %s', epc, payload)
		finally:
			self._idcode_active_requests -= len(batch)
			for _tag in batch:
				self._idcode_queue.task_done()

	async def retrieve_idcode_from_epc(self, tag: dict):
		epc = tag.get('epc')
		if not epc:
			async with self._idcode_update_lock:
				tag['idcode'] = None
			return False, 'Tag without EPC'

		try:
			success, data = await self.xtrack.get_idcode_from_epc(epc=epc)
		except Exception as exc:
			async with self._idcode_update_lock:
				tag['idcode'] = None
			return False, str(exc)

		async with self._idcode_update_lock:
			tag['idcode'] = data if success else None
		return success, data
