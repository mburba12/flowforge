from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from flowforge.connect.replenishment import receive_into_stock
from flowforge.platform.numbering import next_number
from flowforge.platform.services import record_change

from .models import (
    GoodsReceipt,
    GoodsReceiptLine,
    PurchaseOrder,
    PurchaseOrderLine,
    VendorInvoice,
    VendorInvoiceLine,
    VendorProfile,
)
from .schemas import InvoiceCreate, POCreate, ReceiptCreate, VendorCreate


class ProcurementService:
    def __init__(
        self,
        db: AsyncSession,
        tenant_id: UUID,
        user_id: UUID,
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id

    async def vendor(self, data: VendorCreate) -> VendorProfile:

        vendor = VendorProfile(
            tenant_id=self.tenant_id,
            vendor_number=await next_number(self.db, self.tenant_id, "vendor"),
            **data.model_dump(),
        )
        self.db.add(vendor)

        await self.db.commit()
        await self.db.refresh(vendor)

        return vendor

    async def purchase_order(self, data: POCreate) -> PurchaseOrder:

        total = sum(
            (line.quantity * line.unit_price for line in data.lines),
            Decimal("0"),
        )

        purchase_order = PurchaseOrder(
            tenant_id=self.tenant_id,
            po_number=await next_number(self.db, self.tenant_id, "purchase_order"),
            vendor_id=data.vendor_id,
            currency_code=data.currency_code,
            order_date=data.order_date,
            total_amount=total,
            created_by=self.user_id,
        )
        self.db.add(purchase_order)
        await self.db.flush()

        for line_number, line in enumerate(data.lines, start=1):
            self.db.add(
                PurchaseOrderLine(
                    tenant_id=self.tenant_id,
                    purchase_order_id=purchase_order.id,
                    line_number=line_number,
                    **line.model_dump(),
                )
            )

        await record_change(
            self.db,
            self.tenant_id,
            self.user_id,
            "created",
            "purchase_order",
            str(purchase_order.id),
        )

        await self.db.commit()
        await self.db.refresh(purchase_order)

        return purchase_order

    async def receipt(self, data: ReceiptCreate) -> GoodsReceipt:
        po_statement = select(PurchaseOrder).where(
            PurchaseOrder.id == data.purchase_order_id,
            PurchaseOrder.tenant_id == self.tenant_id,
        )
        purchase_order = await self.db.scalar(po_statement)

        receivable_statuses = {
            "approved",
            "sent",
            "partially_received",
        }

        if purchase_order is None or purchase_order.status not in receivable_statuses:
            raise ValueError("Purchase order is not receivable")

        receipt = GoodsReceipt(
            tenant_id=self.tenant_id,
            receipt_number=await next_number(self.db, self.tenant_id, "goods_receipt"),
            purchase_order_id=purchase_order.id,
            receipt_date=data.receipt_date,
            received_by=self.user_id,
        )
        self.db.add(receipt)
        await self.db.flush()

        all_lines_fully_received = True
        stocked: set[UUID] = set()

        for requested_line in data.lines:
            line_statement = select(PurchaseOrderLine).where(
                PurchaseOrderLine.id == requested_line.po_line_id,
                PurchaseOrderLine.purchase_order_id == purchase_order.id,
                PurchaseOrderLine.tenant_id == self.tenant_id,
            )
            purchase_order_line = await self.db.scalar(line_statement)

            if purchase_order_line is None:
                raise ValueError("Purchase order line was not found")

            new_received_quantity = purchase_order_line.received_quantity + requested_line.quantity

            if new_received_quantity > purchase_order_line.quantity:
                raise ValueError("Receipt exceeds ordered quantity")

            purchase_order_line.received_quantity = new_received_quantity

            if new_received_quantity < purchase_order_line.quantity:
                all_lines_fully_received = False

            self.db.add(
                GoodsReceiptLine(
                    tenant_id=self.tenant_id,
                    receipt_id=receipt.id,
                    po_line_id=purchase_order_line.id,
                    quantity=requested_line.quantity,
                )
            )
            if purchase_order_line.product_id is not None:
                stocked.add(purchase_order_line.product_id)
                # A stocked product: what arrives goes straight into inventory.
                await receive_into_stock(
                    self.db,
                    self.tenant_id,
                    self.user_id,
                    purchase_order_line.product_id,
                    requested_line.quantity,
                    purchase_order_line.unit_price,
                    receipt.receipt_number,
                )

        purchase_order.status = "received" if all_lines_fully_received else "partially_received"

        await record_change(
            self.db,
            self.tenant_id,
            self.user_id,
            "created",
            "goods_receipt",
            str(receipt.id),
        )

        await self.db.commit()
        await self.db.refresh(receipt)
        if stocked:
            await self._fill_waiting_orders(stocked)
            await self.db.refresh(receipt)

        return receipt

    async def _fill_waiting_orders(self, product_ids: set[UUID]) -> None:
        """Stock just arrived: reserve approved sales orders that were waiting for it,
        oldest first (each one only if all of its lines can now be reserved)."""
        from sqlalchemy import text

        from flowforge.phase3b.service import CommerceService, Phase3BError

        rows = await self.db.execute(
            text(
                "SELECT DISTINCT o.id, o.order_date, o.order_number FROM sales_orders o"
                " JOIN sales_order_lines l ON l.order_id = o.id"
                " WHERE o.tenant_id = :t AND o.status = 'approved' AND l.product_id = ANY(:p)"
                " ORDER BY o.order_date, o.order_number"
            ),
            {"t": self.tenant_id, "p": list(product_ids)},
        )
        commerce = CommerceService(self.db, self.tenant_id, self.user_id)
        for order_id, *_ in rows.all():
            try:
                await commerce.reserve(order_id)
            except Phase3BError:
                await self.db.rollback()

    async def invoice(self, data: InvoiceCreate) -> VendorInvoice:
        total = sum(
            (line.quantity * line.unit_price for line in data.lines),
            Decimal("0"),
        )

        invoice_data = data.model_dump(exclude={"lines"})

        invoice = VendorInvoice(
            tenant_id=self.tenant_id,
            total_amount=total,
            created_by=self.user_id,
            **invoice_data,
        )
        self.db.add(invoice)
        await self.db.flush()

        for line in data.lines:
            self.db.add(
                VendorInvoiceLine(
                    tenant_id=self.tenant_id,
                    invoice_id=invoice.id,
                    **line.model_dump(),
                )
            )

        await record_change(
            self.db,
            self.tenant_id,
            self.user_id,
            "created",
            "vendor_invoice",
            str(invoice.id),
        )

        await self.db.commit()
        await self.db.refresh(invoice)

        return invoice
