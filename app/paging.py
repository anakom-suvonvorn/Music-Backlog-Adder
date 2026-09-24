"""Tiny pagination helper shared by list pages."""
from __future__ import annotations

from dataclasses import dataclass

PER_PAGE = 100


@dataclass
class Page:
    page: int
    pages: int
    total: int
    per_page: int
    offset: int

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def window(self) -> list[int]:
        """Page numbers to show: a small window around the current page."""
        lo = max(1, self.page - 2)
        hi = min(self.pages, self.page + 2)
        return list(range(lo, hi + 1))


def paginate(total: int, page: int, per_page: int = PER_PAGE) -> Page:
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))
    return Page(page=page, pages=pages, total=total, per_page=per_page,
               offset=(page - 1) * per_page)
