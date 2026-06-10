import pytest

from veridian.banking.customer import Customer
from veridian.banking.services.customer_service import CustomerNotFoundError, CustomerService, DuplicateCustomerError


@pytest.fixture
def customer_service():
    return CustomerService()

def test_create_customer_success(customer_service):
    cust = customer_service.create_customer(
        first_name="John",
        last_name="Doe",
        email="john.doe@example.com",
        phone="+1234567890",
        date_of_birth="1990-01-01",
        nationality="US",
    )
    assert isinstance(cust, Customer)
    assert cust.email == "john.doe@example.com"
    # retrieving by id works
    fetched = customer_service.get_customer(cust.id)
    assert fetched.id == cust.id
    # duplicate email raises
    with pytest.raises(DuplicateCustomerError):
        customer_service.create_customer(
            first_name="Jane",
            last_name="Doe",
            email="john.doe@example.com",
        )

def test_get_customer_not_found(customer_service):
    with pytest.raises(CustomerNotFoundError):
        customer_service.get_customer("nonexistent-id")

def test_update_customer(customer_service):
    cust = customer_service.create_customer(
        first_name="Alice",
        last_name="Smith",
        email="alice@example.com",
    )
    updated = customer_service.update_customer(
        customer_id=cust.id,
        first_name="Alicia",
        phone="+1112223333",
    )
    assert updated.first_name == "Alicia"
    assert updated.phone == "+1112223333"
    assert updated.last_name == cust.last_name

def test_list_and_total(customer_service):
    # start empty
    assert customer_service.total_customers == 0
    assert customer_service.list_customers() == []
    # add two customers
    customer_service.create_customer("Bob", "Brown", "bob@example.com")
    customer_service.create_customer("Carol", "White", "carol@example.com")
    assert customer_service.total_customers == 2
    lst = customer_service.list_customers()
    assert len(lst) == 2
    emails = {c.email for c in lst}
    assert emails == {"bob@example.com", "carol@example.com"}
