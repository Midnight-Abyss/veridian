# Corrected placeholder script for 10-5.py

"""A simple example module to avoid parsing errors.
It demonstrates a basic SQLAlchemy model with a relationship.
"""

from __future__ import annotations

from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()

class Parent(Base):
    __tablename__ = "parents"
    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    children = relationship("Child", back_populates="parent")

class Child(Base):
    __tablename__ = "children"
    id = Column(Integer, primary_key=True)
    parent_id = Column(Integer, ForeignKey("parents.id"))
    name = Column(String, nullable=False)
    parent = relationship("Parent", back_populates="children")

def example() -> None:
    """Placeholder function showing usage of the models."""
    # In a real application, you would create a session and manipulate these models.
    pass
