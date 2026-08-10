from pydantic import BaseModel, Field


class RegisterInfoModel(BaseModel):
	active: bool = Field(..., description='Indicates if the register is active')
	department: str = Field(..., description='Department associated with the register')
	condition: str = Field(..., description='Condition associated with the register')
	location: str = Field(..., description='Location associated with the register')
	description: str = Field(..., description='Description of the register')
	group: str = Field(..., description='Group associated with the register')
	disposition: str = Field(..., description='Disposition associated with the register')
	product: str = Field(..., description='Product associated with the register')
	cost_center: str = Field(..., description='Cost center associated with the register')
