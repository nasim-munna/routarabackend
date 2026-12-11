"""Fill one demo company with a realistic sales team for sales demos.

    python manage.py seed_showcase_company --company demo-distribution-ltd --confirm-showcase

Regions, areas and territories around Dhaka and Chattogram, distributors, 30 shops with GPS locations, a product
list with prices and offers, managers and six sales reps, beats and route plans, monthly targets, two weeks of
attendance, visits and orders (recorded through the same services the mobile app uses, so prices, discounts and
the at-the-shop distance check are applied exactly as in the field), GPS trails, expenses and leave requests.

It only runs on a company that has no products or shops yet, so it can never touch a real customer's records.
The demo account's trial is moved far into the future so the demo never locks. Sample reps can sign in to the
mobile app with their example.com email and DEMO_PASSWORD.
"""
import random
import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

DEMO_PASSWORD = "Demo@12345"
DHAKA = ZoneInfo("Asia/Dhaka")


class Command(BaseCommand):
    help = "Fill a demo company with territories, shops, products, a sales team and two weeks of field work."

    def add_arguments(self, parser):
        parser.add_argument("--company", required=True, help="Company slug")
        parser.add_argument("--confirm-showcase", action="store_true", help="Required: confirms this is a demo company.")

    def handle(self, *args, **opts):
        from tenancy.context import use_company
        from tenancy.models import Company

        if not opts["confirm_showcase"]:
            raise CommandError("Add --confirm-showcase to fill this company with sample data.")
        company = Company.objects.filter(slug=opts["company"]).first()
        if company is None:
            raise CommandError("No company with that slug.")
        with use_company(company):
            from catalog.models import Product
            from trade.models import Outlet

            if Product.objects.exists() or Outlet.objects.exists():
                raise CommandError("This company already has products or shops; showcase data was not added.")
            random.seed(7)
            with transaction.atomic():
                company.trial_ends_at = timezone.now() + timedelta(days=3650)
                company.field_user_limit = max(company.field_user_limit or 0, 25)
                company.save(update_fields=["trial_ends_at", "field_user_limit", "updated_at"])
                self.setup(company)
            self.fieldwork()
        self.stdout.write(self.style.SUCCESS(
            f"Showcase ready for {company.name}: {len(self.outlets)} shops, {len(self.products)} products, "
            f"{len(self.reps)} reps, {self.visits} visits, {self.orders} orders."))
        self.stdout.write(f"Reps sign in to the mobile app with e.g. {self.reps[0].email} / {DEMO_PASSWORD}")

    # ------------------------------------------------------------------------------------------------------

    def setup(self, company):
        from catalog.models import Category, Offer, Product, ProductPrice
        from company.models import Division
        from common.roles import Role
        from fieldwork.models import FieldSettings, NonProductiveReason
        from leave.models import Decision, LeaveRequest
        from expenses.models import Expense
        from planning.models import Beat, BeatOutlet, ItineraryDay, MonthlyTarget
        from territory.models import Area, Region, Territory
        from trade.models import Distributor, Outlet, OutletChannel
        from users.models import User

        from common.dates import business_date

        today = business_date()
        dhaka = Division.objects.filter(name__icontains="Dhaka").first() or Division.objects.first()
        ctg = Division.objects.filter(name__icontains="Chattogram").first() or Division.objects.filter(name__icontains="Chittagong").first() or dhaka
        if dhaka is None:
            raise CommandError("Divisions are missing: run seed_divisions_districts first.")

        settings = FieldSettings.load()
        settings.max_discount_percent = Decimal("5")
        settings.save()
        for name in ("Shop closed", "Owner not present", "Enough stock", "Credit limit reached"):
            NonProductiveReason.objects.get_or_create(name=name)

        r_dhaka = Region.objects.create(name="Dhaka Region", code="DHK")
        r_ctg = Region.objects.create(name="Chattogram Region", code="CTG")
        a_north = Area.objects.create(region=r_dhaka, name="Dhaka North", code="DN")
        a_south = Area.objects.create(region=r_dhaka, name="Dhaka South", code="DS")
        a_ctg = Area.objects.create(region=r_ctg, name="Chattogram City", code="CC")
        zones = [
            ("Gulshan", "GUL", a_north, dhaka, 23.7925, 90.4078),
            ("Mirpur", "MIR", a_north, dhaka, 23.8069, 90.3687),
            ("Dhanmondi", "DHN", a_south, dhaka, 23.7461, 90.3742),
            ("Motijheel", "MOT", a_south, dhaka, 23.7330, 90.4172),
            ("Agrabad", "AGR", a_ctg, ctg, 22.3256, 91.8121),
            ("GEC Circle", "GEC", a_ctg, ctg, 22.3590, 91.8215),
        ]
        self.territories = []
        for name, code, area, division, lat, lng in zones:
            self.territories.append(Territory.objects.create(area=area, division=division, name=name, code=code,
                                                             zone_latitude=lat, zone_longitude=lng, zone_radius_m=3000))

        dist_specs = [("D-001", "Rahman Traders", "Abdur Rahman", "01711000101", "Mohakhali, Dhaka", [0, 1]),
                      ("D-002", "Nabil Enterprise", "Nabil Hossain", "01711000102", "Lalbagh, Dhaka", [2, 3]),
                      ("D-003", "Port City Distribution", "Jashim Uddin", "01811000103", "Agrabad, Chattogram", [4, 5])]
        self.distributors = []
        for code, name, owner, phone, address, zone_ids in dist_specs:
            d = Distributor.objects.create(code=code, name=name, owner_name=owner, phone=phone, address=address)
            d.territories.set([self.territories[i] for i in zone_ids])
            self.distributors.append(d)
        dist_for = {i: d for d, (_, _, _, _, _, ids) in zip(self.distributors, dist_specs) for i in ids}

        channels = {name: OutletChannel.objects.get_or_create(name=name)[0] for name in ("Grocery", "Pharmacy", "Super shop", "Tea stall")}

        cats = {name: Category.objects.get_or_create(name=name)[0] for name in ("Beverages", "Snacks & Biscuits", "Personal Care", "Home Care")}
        product_specs = [
            ("BEV-250", "Mango Juice 250 ml", "Beverages", "pcs", 24, "22", "25"),
            ("BEV-1L", "Mango Juice 1 L", "Beverages", "pcs", 12, "88", "100"),
            ("BEV-WTR", "Drinking Water 500 ml", "Beverages", "pcs", 24, "13", "15"),
            ("BEV-COLA", "Cola 500 ml", "Beverages", "pcs", 24, "36", "40"),
            ("SNK-CHIP", "Potato Chips 50 g", "Snacks & Biscuits", "pcs", 48, "18", "20"),
            ("SNK-BISC", "Butter Biscuits 150 g", "Snacks & Biscuits", "pcs", 36, "42", "50"),
            ("SNK-NOOD", "Instant Noodles 8-pack", "Snacks & Biscuits", "pack", 12, "165", "190"),
            ("PC-SOAP", "Beauty Soap 100 g", "Personal Care", "pcs", 72, "45", "52"),
            ("PC-SHMP", "Shampoo 180 ml", "Personal Care", "pcs", 24, "195", "230"),
            ("PC-PASTE", "Toothpaste 100 g", "Personal Care", "pcs", 48, "88", "100"),
            ("HC-DET", "Detergent Powder 1 kg", "Home Care", "pcs", 20, "128", "150"),
            ("HC-DISH", "Dishwash Bar 300 g", "Home Care", "pcs", 48, "32", "38"),
        ]
        self.products = []
        for sku, name, cat, unit, per_case, tp, mrp in product_specs:
            p = Product.objects.create(sku=sku, name=name, category=cats[cat], unit_name=unit, units_per_case=per_case)
            ProductPrice.objects.create(product=p, trade_price=Decimal(tp), mrp=Decimal(mrp), effective_from=today - timedelta(days=60))
            self.products.append(p)
        Offer.objects.create(title="Buy 10 cases of juice, get 1 free", details="Mango Juice 250 ml and 1 L, this month only.",
                             start_date=today.replace(day=1), end_date=today + timedelta(days=20))
        Offer.objects.create(title="Winter soap bonanza", details="5% extra discount on Beauty Soap for super shops.",
                             start_date=today - timedelta(days=5), end_date=today + timedelta(days=25))

        admin = User.objects.filter(company=company, role=Role.SUPER_ADMIN).first()
        people = [("Shafiqul", "Islam", Role.MANAGER, None), ("Nazmul", "Huda", Role.MANAGER, None),
                  ("Rasel", "Ahmed", Role.EMPLOYEE, 0), ("Sohel", "Rana", Role.EMPLOYEE, 1), ("Rubel", "Hossain", Role.EMPLOYEE, 2),
                  ("Faruk", "Mia", Role.EMPLOYEE, 3), ("Anwar", "Hossain", Role.EMPLOYEE, 4), ("Tareq", "Aziz", Role.EMPLOYEE, 5)]
        self.reps, self.managers = [], []
        for i, (first, last, role, zone) in enumerate(people, start=1):
            u = User.objects.create_user(
                email=f"{first.lower()}.{last.lower()}@example.com", password=DEMO_PASSWORD, company=company,
                first_name=first, last_name=last, phone=f"0171200{i:04d}", role=role, is_account_completed=True,
                division=self.territories[zone].division if zone is not None else dhaka,
                territory=self.territories[zone] if zone is not None else None,
                distributor=dist_for[zone] if zone is not None else None)
            (self.reps if role == Role.EMPLOYEE else self.managers).append(u)

        # 30 shops, five per territory, scattered inside the zone.
        shop_names = ["Bismillah Store", "Al-Madina General Store", "Mayer Doa Store", "Rahim Pharmacy", "New Bhai Bhai Store",
                      "Shapla Super Shop", "Jamuna Departmental", "Tasnim Tea Stall", "Lazz Pharma", "Meena Store",
                      "Rupali Grocery", "Sabuj Bangla Store", "Fresh Mart", "Health Plus Pharmacy", "Nurani Store"]
        self.outlets = []
        for t_i, terr in enumerate(self.territories):
            for k in range(5):
                name = shop_names[(t_i * 5 + k) % len(shop_names)]
                channel = channels["Pharmacy"] if "Pharma" in name else channels["Super shop"] if any(w in name for w in ("Super", "Mart", "Departmental")) \
                    else channels["Tea stall"] if "Tea" in name else channels["Grocery"]
                o = Outlet.objects.create(
                    code=f"{terr.code}-{k + 1:03d}", name=f"{name} ({terr.name})", owner_name=random.choice(["Karim", "Jalal", "Babul", "Selim", "Rafiq"]),
                    phone=f"0181{t_i}{k}00{random.randint(1000, 9999)}", address=f"Road {random.randint(1, 30)}, {terr.name}",
                    channel=channel, territory=terr, distributor=dist_for[t_i],
                    latitude=terr.zone_latitude + random.uniform(-0.012, 0.012), longitude=terr.zone_longitude + random.uniform(-0.012, 0.012),
                    status=Outlet.Status.APPROVED, created_by=admin, approved_by=admin)
                self.outlets.append(o)
        # Two field-tagged shops still waiting for a manager.
        for terr in self.territories[:2]:
            Outlet.objects.create(client_id=uuid.uuid4(), name=f"New Shop near {terr.name} Bazar", owner_name="Hanif", phone="01911000000",
                                  address=f"{terr.name} Bazar", channel=channels["Grocery"], territory=terr, distributor=dist_for[self.territories.index(terr)],
                                  latitude=terr.zone_latitude + 0.004, longitude=terr.zone_longitude - 0.004, status=Outlet.Status.PENDING,
                                  created_by=self.reps[self.territories.index(terr)])

        self.beats = {}
        for t_i, terr in enumerate(self.territories):
            shops = [o for o in self.outlets if o.territory_id == terr.id]
            beats = []
            for b, part in enumerate((shops[:3], shops[2:])):
                beat = Beat.objects.create(territory=terr, name=f"{terr.name} Route {'AB'[b]}", code=f"{terr.code}-R{b + 1}")
                for seq, o in enumerate(part, start=1):
                    BeatOutlet.objects.create(beat=beat, outlet=o, sequence=seq)
                beats.append(beat)
            self.beats[terr.id] = beats

        for i, rep in enumerate(self.reps):
            for d in range(-14, 8):
                day = today + timedelta(days=d)
                if day.weekday() == 4:   # Friday
                    continue
                ItineraryDay.objects.create(employee=rep, date=day, beat=self.beats[rep.territory_id][d % 2])
            MonthlyTarget.objects.create(employee=rep, month=today.replace(day=1), amount=Decimal(350000 + i * 25000))

        reasons = {"Casual": LeaveRequest.Kind.CASUAL, "Sick": LeaveRequest.Kind.SICK, "Annual": LeaveRequest.Kind.ANNUAL}
        for rep, kind, start, days, status, why in [
            (self.reps[1], "Sick", -9, 1, Decision.APPROVED, "Fever"),
            (self.reps[3], "Casual", 3, 2, Decision.PENDING, "Family program in Bogura"),
            (self.reps[5], "Annual", 10, 4, Decision.PENDING, "Vacation"),
            (self.reps[0], "Casual", -4, 1, Decision.REJECTED, "Personal work"),
        ]:
            LeaveRequest.objects.create(employee=rep, kind=reasons[kind], start_date=today + timedelta(days=start),
                                        end_date=today + timedelta(days=start + days - 1), reason=why, status=status,
                                        decided_by=self.managers[0] if status != Decision.PENDING else None,
                                        rejection_reason="Month-end closing week." if status == Decision.REJECTED else "")
        for rep, back, cat, amount, status, note in [
            (self.reps[0], 2, Expense.Category.TRANSPORT, "350", Decision.APPROVED, "Rickshaw and CNG for the route"),
            (self.reps[1], 1, Expense.Category.FOOD, "180", Decision.PENDING, "Lunch"),
            (self.reps[2], 3, Expense.Category.PHONE, "300", Decision.APPROVED, "Mobile data pack"),
            (self.reps[4], 1, Expense.Category.TRANSPORT, "520", Decision.PENDING, "Bus to Halishahar distributor"),
            (self.reps[5], 5, Expense.Category.OTHER, "250", Decision.REJECTED, "Printing (no receipt)"),
        ]:
            Expense.objects.create(employee=rep, date=today - timedelta(days=back), category=cat, amount=Decimal(amount), note=note, status=status,
                                   decided_by=self.managers[0] if status != Decision.PENDING else None,
                                   rejection_reason="Please attach a receipt." if status == Decision.REJECTED else "")

    def fieldwork(self):
        """Two weeks of work per rep, through the app's own services (visit -> order), plus attendance and GPS trails."""
        from attendance.models import Attendance
        from fieldwork.models import DayEnd, NonProductiveReason
        from fieldwork.services import record_order, record_visit
        from location.models import LocationSnapshot
        from leave.models import Decision, LeaveRequest

        from common.dates import business_date

        tz = DHAKA
        today = business_date()
        reasons = list(NonProductiveReason.objects.values_list("id", flat=True))
        self.visits = self.orders = 0
        for rep in self.reps:
            shops = [o for o in self.outlets if o.territory_id == rep.territory_id]
            for back in range(14, -1, -1):
                day = today - timedelta(days=back)
                if day.weekday() == 4:
                    continue
                if LeaveRequest.objects.filter(employee=rep, status=Decision.APPROVED, start_date__lte=day, end_date__gte=day).exists():
                    continue
                start = timezone.make_aware(datetime.combine(day, time(9, random.randint(0, 25))), tz)
                last_moment = timezone.now() - timedelta(minutes=10)
                if start > last_moment:
                    continue
                Attendance.objects.create(user=rep, date=day, timestamp=start, type=Attendance.Type.CHECK_IN,
                                          latitude=rep.territory.zone_latitude, longitude=rep.territory.zone_longitude)
                moment = start
                for shop in random.sample(shops, k=min(len(shops), random.randint(4, 5))):
                    moment = moment + timedelta(minutes=random.randint(25, 55))
                    if moment > last_moment:
                        break
                    lat, lng = shop.latitude + random.uniform(-0.0002, 0.0002), shop.longitude + random.uniform(-0.0002, 0.0002)
                    snap = LocationSnapshot.objects.create(user=rep, latitude=lat, longitude=lng)
                    LocationSnapshot.objects.filter(pk=snap.pk).update(created_at=moment)   # created_at is auto_now_add
                    productive = random.random() < 0.7
                    visit_id = str(uuid.uuid4())
                    record_visit(rep, {"clientId": visit_id, "capturedAt": moment.isoformat(), "outletId": shop.id,
                                       "outcome": "PRODUCTIVE" if productive else "NON_PRODUCTIVE",
                                       "reasonId": None if productive else random.choice(reasons),
                                       "latitude": lat, "longitude": lng, "note": ""})
                    self.visits += 1
                    if productive:
                        lines = [{"productId": p.id, "quantity": random.choice([6, 12, 12, 24, 24, 48])}
                                 for p in random.sample(self.products, k=random.randint(2, 5))]
                        record_order(rep, {"clientId": str(uuid.uuid4()), "visitClientId": visit_id, "capturedAt": (moment + timedelta(minutes=8)).isoformat(),
                                           "outletId": shop.id, "lines": lines, "discountPercent": random.choice([0, 0, 2, 3, 5])})
                        self.orders += 1
                end = moment + timedelta(minutes=random.randint(40, 90))
                if back > 0 and end < last_moment:
                    Attendance.objects.create(user=rep, date=day, timestamp=end, type=Attendance.Type.CHECK_OUT,
                                              latitude=rep.territory.zone_latitude, longitude=rep.territory.zone_longitude)
                    DayEnd.objects.create(employee=rep, date=day, closed_at=end + timedelta(minutes=1))
