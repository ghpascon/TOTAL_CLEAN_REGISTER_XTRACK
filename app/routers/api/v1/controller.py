import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse, RedirectResponse
from smartx_rfid.utils.path import get_prefix_from_path

from app.services import rfid_manager
from app.schemas.controller import RegisterInfoModel
from app.core import settings

router_prefix = get_prefix_from_path(__file__)
router = APIRouter(prefix=router_prefix, tags=[router_prefix])


@router.get(
	'/controller_info',
	summary='Get RFID info',
)
async def controller_info():
	controller = rfid_manager.controller

	# Monta dict nome: tipo para atributos e métodos públicos
	info = {}
	for name in dir(controller):
		if name.startswith('_'):
			continue
		attr = getattr(controller, name)
		if callable(attr):
			info[name] = f'function ({type(attr).__name__})'
		else:
			info[name] = type(attr).__name__
	return info


# XTRACK GET
@router.get(
	'/get_departments',
	summary='Get departments from XTRACK',
)
async def get_departments():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_departments()
	if success:
		return sorted([d.get('NAME') for d in data])
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch departments from XTRACK'},
		)


@router.get(
	'/get_conditions',
	summary='Get conditions from XTRACK',
)
async def get_conditions():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_conditions()
	if success:
		return sorted([d.get('NAME') for d in data])
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch conditions from XTRACK'},
		)


@router.get(
	'/get_locations',
	summary='Get locations from XTRACK',
)
async def get_locations():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_locations()
	if success:
		return sorted(
			[
				d.get('NAME')
				for d in data
				if settings.LOCATION_PREFIX is None
				or d.get('NAME').lower().startswith(settings.LOCATION_PREFIX.lower())
			]
		)
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch locations from XTRACK'},
		)


@router.get(
	'/get_groups',
	summary='Get groups from XTRACK',
)
async def get_groups():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_groups()
	if success:
		return sorted([d.get('NAME') for d in data])
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch groups from XTRACK'},
		)


@router.get(
	'/get_dispositions',
	summary='Get dispositions from XTRACK',
)
async def get_dispositions():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_dispositions()
	if success:
		return sorted([d.get('NAME') for d in data])
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch dispositions from XTRACK'},
		)


@router.get(
	'/get_products',
	summary='Get products from XTRACK',
)
async def get_products():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_products()
	if success:
		return [d.get('IDCODE') for d in data]
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch products from XTRACK'},
		)


@router.get(
	'/get_cost_centers',
	summary='Get cost centers from XTRACK',
)
async def get_cost_centers():
	controller = rfid_manager.controller
	success, data = await controller.xtrack.get_cost_centers()
	if success:
		return sorted([d.get('NAME') for d in data])
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Failed to fetch cost centers from XTRACK'},
		)


# REGISTER INFO
@router.post(
	'/set_register_info',
	summary='Set register info for XTRACK',
)
async def set_register_info(register_info: RegisterInfoModel):
	rfid_manager.controller.register_info = register_info.model_dump()
	logging.info(f'Register info set: {rfid_manager.controller.register_info}')
	rfid_manager.controller.tags.clear()
	return RedirectResponse(url='/', status_code=303)


@router.get(
	'/get_register_info',
	summary='Get register info for XTRACK',
)
async def get_register_info():
	if rfid_manager.controller.register_info is None:
		return JSONResponse(
			status_code=404,
			content={'error': 'Register info not set'},
		)
	return rfid_manager.controller.register_info


@router.delete(
	'/clear_register_info',
	summary='Clear register info for XTRACK',
)
async def clear_register_info():
	rfid_manager.controller.register_info = None
	logging.info('Register info cleared')
	return JSONResponse(
		status_code=200,
		content={'message': 'Register info cleared successfully'},
	)


@router.post(
	'/save_tags_to_xtrack',
	summary='Save tags to XTRACK',
)
async def save_tags_to_xtrack():
	success, data = await rfid_manager.controller.save_tags_to_xtrack()
	if success:
		rfid_manager.controller.tags.clear()
		return JSONResponse(
			status_code=200,
			content={'message': 'Tags salvas com sucesso no XTRACK', 'data': data},
		)
	else:
		return JSONResponse(
			status_code=500,
			content={'error': 'Falha ao salvar tags no XTRACK', 'details': data},
		)
