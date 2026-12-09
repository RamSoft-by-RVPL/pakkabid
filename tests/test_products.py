"""What the firm sells, read from its own words, and matched to tender items by meaning."""
from datetime import date, datetime

import pytest

from tender_agent import products as P
from tender_agent import rules


@pytest.mark.parametrize("product,item,status", [
    # same thing in other words
    ("stainless steel vessels", "SS Utensils (Patila)", "match"),
    ("steel almirah", "Steel Cupboard (V2) (Q2)", "match"),
    ("LED lights", "LED Luminaire For Road And Street Lights Conforming To IS 10322 (Part 5/Section 3) (V3) (Q2)", "match"),
    ("blood gas analyser", "Blood Gas Analyzer (V2) (Q2)", "match"),
    ("office chair", "Revolving Chair (V5) (Q2)", "match"),
    ("desktop computer", "Entry and Mid Level Desktop Computer (Q2)", "match"),
    ("office furniture", "Steel Almirah (V2)", "match"),
    # the same kind of thing, but not quite
    ("stainless steel vessels", "Aluminium Cooking Utensils (V2)", "partly"),
    ("CCTV camera", "Dslr / Compact / Handheld Camcorder Or Video Cameras (V2) (Q2)", "partly"),
    ("CCTV camera", "AMC of Integrated Security and Surveillance System - CCTV cameras and DVRs/NVRs, monitors", "partly"),
    # different things
    ("steel almirah", "Blood Gas Analyzer (V2) (Q2)", "none"),
    ("laptop", "Entry and Mid Level Desktop Computer (Q2)", "none"),
    ("chair", "Hospital bed", "none"),
])
def test_match_by_meaning(product, item, status):
    assert P.match([product], item)["status"] == status


def test_match_explains_itself():
    m = P.match(["stainless steel vessels"], "SS Utensils (Patila)")
    assert "vessel = utensil" in m["why"] and "SS = stainless steel" in m["why"]
    m = P.match(["stainless steel vessels"], "Aluminium Cooking Utensils (V2)")
    assert any("aluminium, not stainless steel" in w for w in m["why"])


def test_many_items_in_one_bid():
    m = P.match(["desktop computer"], "Core i3 14th gen desktop , Core I3 14th gen laptop , MS Office academic for desktop")
    assert m["items"] == 3 and 1 <= m["matched"] < 3


def test_describe_reads_the_judges_example():
    d = P.describe("We make stainless steel vessels in Ludhiana, about 1,000 units a month. Turnover around 2 crore, "
                   "in business since 2017. Udyam registered.", today=date(2026, 12, 7))
    assert [p["name"] for p in d["products"]] == ["stainless steel vessels"] and d["products"][0]["role"] == "make"
    assert d["capacity"]["units"] == 1000 and d["capacity"]["per"] == "month" and d["capacity"]["per_year"] == 12000
    assert d["figures"] == {"avg_turnover_lakh": 200.0, "experience_years": 9.0, "is_oem": True, "is_mse": True,
                            "place": "Ludhiana"}
    assert "1,000 units a month" in d["said"]["capacity"]


def test_describe_a_trader_with_a_hard_limit():
    d = P.describe("We are authorised dealers of HP printers, toners and laptops. We can supply only 1,000 units. "
                   "Our turnover is Rs 45 lakh. 6 years of experience.")
    assert [p["name"] for p in d["products"]] == ["HP printers", "toners", "laptops"]
    assert {p["role"] for p in d["products"]} == {"trade"}
    assert d["capacity"]["units"] == 1000 and d["capacity"]["per"] is None
    assert d["figures"]["is_oem"] is False and d["figures"]["avg_turnover_lakh"] == 45 and d["figures"]["experience_years"] == 6


def test_describe_finds_nothing_in_nothing():
    d = P.describe("")
    assert d["products"] == [] and d["capacity"] is None and d["figures"] == {}


def _bid(item, qty=None, days=None):
    f = {"item_category": item, "quantity": qty, "delivery_days": days}
    return {"bid_no": "GEM/2026/B/1", "file": "x.pdf", "recognised": True, "fields": f, "sources": {}, "clauses": {}, "atc": []}


def _fit(parsed, **profile):
    r = rules.evaluate(parsed, {"avg_turnover_lakh": 100, "experience_years": 5, **profile}, today=datetime(2026, 12, 7))
    return {c["id"]: c for c in r["checks"] if c["id"] in ("product", "capacity")}


def test_no_list_no_check():
    assert _fit(_bid("SS Utensils")) == {}


def test_product_check_pass_review_fail():
    assert _fit(_bid("SS Utensils (Patila)"), sells="stainless steel vessels")["product"]["status"] == "pass"
    assert _fit(_bid("Aluminium Utensils"), sells="stainless steel vessels")["product"]["status"] == "review"
    c = _fit(_bid("Blood Gas Analyzer"), sells="stainless steel vessels")["product"]
    assert c["status"] == "fail" and "stainless steel vessels" in c["reason"]


def test_capacity_against_quantity_and_days():
    cap = {"units": 1000, "per": "month", "per_year": 12000, "unit": "units"}
    prof = {"sells": "stainless steel vessels", "products": [{"name": "stainless steel vessels", "role": "make"}], "capacity": cap}
    assert _fit(_bid("SS Utensils", 400, 30), **prof)["capacity"]["status"] == "pass"
    assert _fit(_bid("SS Utensils", 1500, 30), **prof)["capacity"]["status"] == "review"  # within twice the rate
    c = _fit(_bid("SS Utensils", 5000, 30), **prof)["capacity"]
    assert c["status"] == "fail" and "986" in c["reason"]


def test_a_hard_limit_is_a_limit():
    prof = {"sells": "laptops", "capacity": {"units": 1000, "per": None, "per_year": None, "unit": "units"}}
    assert _fit(_bid("Laptop - Notebook", 1200, 30), **prof)["capacity"]["status"] == "fail"
    assert _fit(_bid("Laptop - Notebook", 800, 30), **prof)["capacity"]["status"] == "pass"


def test_a_making_rate_does_not_limit_traded_goods():
    prof = {"sells": "laptops", "products": [{"name": "laptops", "role": "trade"}],
            "capacity": {"units": 10, "per": "month", "per_year": 120, "unit": "units"}}
    assert "capacity" not in _fit(_bid("Laptop - Notebook", 1200, 30), **prof)


def test_sells_line_is_the_list_and_products_lend_the_role():
    prof = {"sells": "vessels, chairs", "products": [{"name": "Vessels", "role": "trade"}], "is_oem": True}
    assert P.from_profile(prof) == [{"name": "vessels", "role": "trade"}, {"name": "chairs", "role": "make"}]


# ---- found by comparing with an independent AI reading (2026-12-07)

@pytest.mark.parametrize("product,item,status", [
    ("curtains and furnishing", "Curtains (V2) (Q3)", "match"),          # a firm selling "X and Y" sells X
    ("safes and lockers", "Safes (V3) ISI Marked to IS 550 (Q2)", "match"),
    ("medical equipment", "Blood Gas Analyzer (V2) (Q2)", "match"),      # a broad word covers its kinds
    ("medical equipment", "Operating Table (V2) (Q2)", "match"),
    ("tractors and farm machinery", "Crop Reaper and Binder (Q2) ( PAC Only )", "match"),
    ("sports equipment", "Sports Mats (V2) (Q3)", "match"),
    ("electrical switchgear", "Residual Current Operated Circuit Breakers (RCCB) without Integral Overcurrent Protection", "match"),
    ("steel pipes", "Steel Tubes, Tubulars ISI marked to IS 1239 (part-1)V2 (Q2)", "match"),
    ("solar pumps", "Solar Photovoltaic Water Pumping Systems (V2) as per MNRE Specification (Q3)", "match"),
    ("food products", "Jaggery (????) (Q3)", "match"),
    ("cattle fodder", "Straw / Bhusa (Q3)", "match"),
    ("kitchen utensils", "SUPPLY OF UTENSILS/ CROCKERIES AND OTHER KITCHEN ITEMS", "match"),
    ("housekeeping services", "Manpower Outsourcing Services - Housekeeping", "match"),
    # and the false ones it found
    ("food products", "Tool kit for Food Processing – Amethi - under ODOP Scheme", "none"),  # a kit made for food work is not food (changed 2026-12-07)
    ("food products", "Internal Combustion Engine Crankcase Oils for Automotive Application (V2)", "none"),
    ("computer AMC", "Entry and Mid Level Desktop Computer (Q2)", "none"),
    ("security guard services", "Manpower Hiring for Financial Services - Onsite; Chartered Accountant", "none"),
    ("stainless steel vessels", "Vitreous china flat back wash basin , Vitreous china orissa type W C pan of size 580 mm", "none"),
    ("desktop computers", "Computer Total Security 3 years software OFFLINE ACTIVATION", "partly"),
])
def test_matches_checked_against_an_ai_reading(product, item, status):
    assert P.match([product], item)["status"] == status


@pytest.mark.parametrize("text,names,capacity", [
    ("Kumar Traders: dealers of steel utensils and pressure cookers.", ["steel utensils", "pressure cookers"], None),
    ("We are authorised dealers of HP and Dell laptops.", ["HP laptops", "Dell laptops"], None),
    ("Manufacturer of office chairs and steel almirahs. Capacity 50 chairs per day.", ["office chairs", "steel almirahs"], (50, "day")),
    ("Our factory produces 20,000 LED bulbs every month.", ["LED bulbs"], (20000, "month")),
    ("We manufacture TMT bars; annual capacity 5000 tonnes.", ["TMT bars"], (5000, "year")),
    ("Fabricators of steel wheelbarrows and garden tools, Rajkot; 2,500 nos per month.", ["steel wheelbarrows", "garden tools"], (2500, "month")),
    ("Our turnover is 50 lakh per annum and we have 4 years experience in supply of computer peripherals.", ["computer peripherals"], None),
    ("We can deliver at most 200 hospital beds.", ["hospital beds"], (200, None)),
    ("We sell nothing yet.", [], None),
])
def test_describe_reads_more_ways_of_saying_it(text, names, capacity):
    d = P.describe(text)
    assert [p["name"] for p in d["products"]] == names
    got = d["capacity"] and (d["capacity"]["units"], d["capacity"]["per"])
    assert got == capacity if capacity else d["capacity"] is None


def test_describe_reads_not_an_mse_and_a_bare_year_count():
    d = P.describe("Not an MSE. Kumar Traders: dealers of steel utensils. Turnover 40 lakh, 3 years.")
    assert d["figures"]["is_mse"] is False and d["figures"]["experience_years"] == 3


# found by setting up firms of many kinds (December 2026): a service firm gets service bids, a goods firm goods
@pytest.mark.parametrize("product,item,status", [
    ("repair of desktops and printers", "Computer Printer (V2) (Q2)", "none"),
    ("repair of desktops and printers", "Annual Maintenance Service - Desktops, Laptops and Peripherals - Multifunction Printer (Monochrome)", "match"),
    ("computer AMC", "Annual Maintenance Service - Desktops, Laptops and Peripherals - Desktop PC; Acer", "match"),
    ("computer AMC", "AMC of Integrated Security and Surveillance System - CCTV cameras and DVRs/NVRs", "none"),
    ("photocopier maintenance", "Leasing in of Commercial Properties - Office Space; Wet Lease (maintenance to be borne by lessor)", "none"),
    ("photocopier maintenance", "Full Service and Maintenance Contracts of Photocopier Machine - Multifunction Printer (Print, Scan, Copy); xerox", "match"),
    ("security guards", "Security Manpower Service (Version 2.0) - Office/Commercial/Institutions/ Residential; Unarmed Security Guard", "match"),
    ("security guards", "Desktop PC i5 ACER HP Dell and Wipro Printer HP Canon EPSON Samsung UPS Microtek V Guard etc", "none"),
    ("cleaning and sanitation services", "Cleaning, Sanitation and Disinfection Service - Outcome Based - Office/Commercial/Institutions/Residential", "match"),
    ("housekeeping services", "Bathing Soap", "none"),
    ("chartered accountant services", "Manpower Hiring for Financial Services - Onsite; Chartered Accountant", "match"),
    ("chartered accountant services", "Leave Account Book 20 pages As per sample", "none"),
    ("accounting", "Accounting software (V2) (Q2)", "none"),
    ("software licences", "Lice Comb Likhole", "none"),
    ("MS Office", "MS OFFICE 2024 PROFESSIONAL PLUS", "match"),
    ("cables", "High Strength Deformed Steel Bars and Wires for Concrete Reinforcement (V2) ISI marked to IS 1786 (Q2)", "none"),
    ("MCB", "4 Port PoE Switch", "none"),
    ("tables", "Table Top Hemoglobinometer (V2) (Q2)", "none"),
    ("commercial kitchen equipment", "Electric weight Machine , Gravy Machine , Dough Kneader Machine 25 KG , Chapati Bhatti Big , SS Stock Pot Range Single Burner", "match"),
])
def test_service_and_goods_kept_apart(product, item, status):
    assert P.match([product], item)["status"] == status


def test_one_item_in_a_long_bid_of_other_things_is_not_the_firms():
    bid = " , ".join(["Bathing Soap", "Laundry Soap", "Candle", "Matchbox", "Gel Pen", "Broom", "Phenyl", "Mop", "Bucket"])
    m = P.match(["gel pens"], bid)
    assert m["status"] != P.MATCH and not P.fits(m) and any("items in this bid" in w for w in m["why"])
    gym = "Multi Station Gym (V3) (Q2) , Stationary Exercise Bike (V2) (Q3) , Multi Adjustable Bench (V2) (Q3) , Wrist Curl Machine (Q4)"
    assert P.fits(P.match(["gym equipment", "exercise bikes"], gym))


def test_fits_leaves_out_goods_for_a_service_bid():
    m = P.match(["CCTV camera"], "AMC of Integrated Security and Surveillance System - CCTV cameras and DVRs/NVRs, monitors")
    assert m["status"] == P.PARTLY and not P.fits(m)
    assert P.fits(P.match(["hay"], "Hay Baled"))


def test_a_service_bids_details_are_not_more_items():
    m = P.match(["computer AMC"], "Annual Maintenance Service - Desktops, Laptops and Peripherals - Desktop PC; Acer")
    assert m["status"] == P.MATCH and m["items"] == 1 and m["matched"] == 1


def test_describe_a_service_firm():
    d = P.describe("We provide security guards and housekeeping staff to offices in Pune. Turnover 3 crore.")
    assert [p["name"] for p in d["products"]] == ["security guards", "housekeeping staff"]
    d = P.describe("We do AMC of computers and printers for government offices.")
    assert [p["name"] for p in d["products"]] == ["AMC of computers", "AMC of printers"]
    assert [p["name"] for p in P.describe("We offer cleaning and sanitation services.")["products"]] == ["cleaning services", "sanitation services"]


@pytest.mark.parametrize("item,status", [
    ("AMC of Integrated Security and Surveillance System - CCTV cameras and DVRs/NVRs, monitors", "none"),
    ("Security Manpower Service (Version 2.0) - Office/Commercial/Institutions/ Residential; Watch and Ward", "match"),
])
def test_security_guards_are_not_cctv_upkeep(item, status):
    assert P.match(["security guards"], item)["status"] == status


@pytest.mark.parametrize("firm,item", [
    (["tables"], "High End Laptop - Notebook (Q2) , Tablet Computer (V2) (Q2)"),  # a tablet is not a table
    (["files"], "Endodontic Files (V2) (Q3)"),                                    # dental tools, not office files
    (["steel tubes"], "ET TUBE 6.5 , ET TUBE 7.5 , ET TUBE 3"),                   # breathing tubes
    (["steel plates"], "Stationary Lead-Acid Cells and Batteries with Tubular Positive Plates Conforming To IS 1651"),
    (["desktop computers"], "Computer Based Training System for Safety Awareness"),
    (["computer AMC"], "Manpower Outsourcing Services - Fixed Remuneration - Admin; Data Entry Operator; HSC with computer"),
    (["manpower supply"], "Manpower Hiring for Financial Services - Onsite; Chartered Accountant"),
])
def test_look_alikes_stay_out_of_the_firms_list(firm, item):
    assert not P.fits(P.match(firm, item))


@pytest.mark.parametrize("firm,item", [
    (["chartered accountant services", "tax audit"], "Manpower Hiring for Financial Services - Onsite; Chartered Accountant"),
    (["manpower supply"], "Manpower Outsourcing Services - Minimum wage - Unskilled; Not Required; Others"),
    (["security guards"], "Security Manpower Service (Version 2.0) - Hotel, Banks; Armed Security Guard"),
    (["software licences"], "Design Software (Q2)"),
])
def test_the_right_bids_stay_in_the_firms_list(firm, item):
    assert P.fits(P.match(firm, item))


# checked against an independent review of 14 test firms' lists (2026-12-07)
@pytest.mark.parametrize("firm,item", [
    (["gym equipment"], "TREAD MILL , FLAT CHEST PRESS , INCLINED CHEST PRESS , LEG PRESS"),
    (["gym equipment"], "Exercise Ball (V2) (Q3)"),
    # gym bids GeM listed on 2026-12-07 that were missed before
    (["gym equipment"], "Functional Trainer , Smith Machine , Shoulder Press Machine , Lat Pull Down and Seated Row"),
    (["gym equipment"], "Cable Cross Over , High Lat and Rowing Pulley , Leg Curl and Leg Extension"),
    (["gym equipment"], "Olympic Flat Bench With Stand , Olympic Incline Bench With Stand , Smith Machine"),
    (["gym equipment"], "Adjustable Mudgar 4 to 5 kg , Adjustable Mudgar 7 kg , Gada 6 Kg"),
    (["gym equipment"], "Urethane Dumbbell Weight of 7.5 Kg each in pair , Urethane Dumbbell Weight of 12.5 Kg each in pair"),
    (["gym equipment"], "Vertical bar with chinups , Seatup board , Dip Stand , Gym ball , Skipping Rope"),
    (["exercise bikes"], "Spin Bike , Recumbent Bike"),
    (["surgical items"], "Absorbable surgical suture VICRYL Size 2/0 , Absorbable surgical suture VICRYL Size 3/0"),
    (["injections"], "Disposable Syringe 2ml , Inj Bupivacaine 10ml , Inj Frusemide , Inj Ondansetron"),
    (["MCB", "RCCB"], "MCB- 4POLE, 32A, 415 V , MCB- 3POLE, 63A, 415 V , RCCB 4 POLE 63A"),
    (["stationery"], "Facility Management Services - LumpSum Based - Stationery For Election; Stationery For Election"),
    (["LED street lights"], "Facility Management Services - LumpSum Based - Commercial; SUPPLY AND INSTALLATION WORK OF 30 WATT SOLAR LED STREET LIGHT"),
    (["tax audit"], "Custom Bid for Services - CONCURRENT AUDIT FOR FY 2023- 24 AND 2024-25"),
    (["TMT steel bars"], "High Strength Deformed Steel Bars and Wires for Concrete Reinforcement (V2) ISI marked to IS 1786 (Q2)"),
    (["desktop computers"], "Fixed Computer Workstation (Q2)"),
])
def test_reviewed_bids_the_firm_wants(firm, item):
    assert P.fits(P.match(firm, item))


@pytest.mark.parametrize("firm,item", [
    (["cables"], "Camera for CCTV System (V3) (Q2) , Video Recorder for CCTV System (V2) (Q2) , Ethernet Cables (Q2)"),
    (["Windows"], "Processor Intel Core i5 210H RAM 16 GB 512 GB SSD WIndows 11 Screen 15.6 inch Laptop"),
    (["straw"], "Alpha A. I. Straw"),
    (["cleaning and sanitation services"], "Biomedical Waste Management Service - weight basis - Collection, Lifting; cleaning"),
    (["cleaning and sanitation services"], "Repair and Overhauling Service - PART TASKING OF DEPAINTING AND CLEANING OF EXTERNAL SURFACE"),
    (["repair of desktops and printers"], "Assets Insurance Service - All Risk Policy, SCP policy for Laptops, Printers"),
    (["batteries"], "Custom Bid for Services - Agency for Printing & Binding of Shutdown Book, Pocket cell"),
    (["steel tubes"], "Spinal Needle 26 Number , SUCTION TUBE 08 Number , FEEDING TUBE 06 Number , RYLES TUBE Number 16"),
    (["steel utensils"], "Sterlization Containers Set for CVTS OT"),
    (["footballs", "sports balls"], "Naphthalene Balls (Q3)"),
])
def test_reviewed_bids_the_firm_does_not_want(firm, item):
    assert not P.fits(P.match(firm, item))


# a furniture firm's demo list on 2026-12-07 showed these; none is a bid for furniture
@pytest.mark.parametrize("item", [
    "Bullet Camera , Dome Camera , Network Video Recorder , SAN Storage , LED Display , 42U Portable Networking/Server Rack",
    "10 Amp Modular Switch , 10 Amp Modular Socket , 6 way modular Gang Box , 8 way modular Gang Box , Fan Regulator",
    "Real Time PCR Machine (V2) (Q2) , Bio Safety Cabinet A2 , Centrifuge-Refrigerated high speed , Autoclave",
    "Tilt Table , Treatment Table , Quadriceps Chair , Parallel Bar , Static Cycle , Thera Band",
    "Multi Adjustable Bench (V2) (Q3) , Flat Gym Bench (V2) (Q4) , Functional Trainer (Q4) , Preacher curl bench (Q3)",
    "Design Workstations Type-1 (64 GB RAM, 16 GB Graphics, 27 Display) , Design Workstations Type-2 (128 GB RAM)",
    "Writing Pens (Q4) , Staple Pins/Staples(V3) (Q4) , Electrical Extension Box (V4) (Q4)",
    "LASERJET MULTIFUNCTIONAL PRINTER , PHOTOCOPY MACHINE (BIG) , DESKTOP COMPUTER WITH KEYBOARD MOUSE UPS , "
    "OFFICE TABLE , OFFICE CHAIR , LED TV , Split AC , UPS 2 KVA , Toner Cartridge",
    "Set Top Box", "Air Hockey Table", "Wheel Chair", "Bed Sheet", "Table Cloth",
])
def test_furniture_look_alikes_stay_out(item):
    assert not P.fits(P.match(["Furniture"], item))


# store lists that name the furniture first ("Chair Easy") are furniture
@pytest.mark.parametrize("item", [
    "Almirah Steel Medium , Chair Dining JCOs OR , Chair Verandah , Charpoy IP Hard Top , Rack Shoe Steel , Table Centre",
    "Chair Computer , Sofa set 4 seater with cushion , Table dressing ladies with mirror , Table Writing , Side board , Teapoy",
])
def test_noun_first_furniture_lists_are_furniture(item):
    m = P.match(["Furniture"], item)
    assert m["status"] == P.MATCH and P.fits(m)


def test_a_bid_mostly_for_other_things_is_one_to_check_first():
    m = P.match(["Furniture"], "Desktop Computer , Laser Printer , Scanner , Toner Cartridge , Computer Table , Computer Chair")
    assert m["status"] == P.PARTLY and any("other things" in w for w in m["why"])


@pytest.mark.parametrize("item", ["procurement of raw material for furniture",
                                  "Tool kit for Furniture – Shravasti - under ODOP Scheme of Govt. of Uttar Pradesh"])
def test_things_made_for_furniture_are_not_furniture(item):
    assert not P.fits(P.match(["Furniture"], item))


STATIONERY = [{"name": n, "role": "trade"} for n in ("stationery", "a4 paper", "ball pen", "register")]


@pytest.mark.parametrize("item", ["Insulin Pen Needle (V2) (Q2)", "Evolocumab 140 mg/ml, 1ml Pen Injector", "Pen Drive 64 GB",
                                  "Pen Torch", "Practice Cone Marker 15", "high end laptop/notebook , laptop with m5 chipset"])
def test_a_pen_or_marker_that_is_not_for_writing_is_not_stationery(item):
    assert P.match(STATIONERY, item)["status"] == P.NONE


@pytest.mark.parametrize("item,thing", [("Ball Pen Blue", "pen"), ("Register 200 pages", "register"), ("Paper A4 Ream", "paper"),
                                        ("Battery AA", "battery"), ("Shirt Light Blue", "shirt"), ("Gel Pen Black", "gelpen")])
def test_a_colour_size_or_unit_after_the_thing_is_not_the_thing(item, thing):
    assert P.head(item) == thing


def test_store_list_stationery_with_colours_and_units_matches():
    for item in ("Ball Pen Blue", "Register 200 pages", "Paper A4 Ream"):
        assert P.match(STATIONERY, item)["status"] == P.MATCH, item


@pytest.mark.parametrize("sells,item", [
    ("water purifier, ro water purifier", "Oil Filter , Fuel Filter , Water Separator , Self Starter"),
    ("water purifier", "20 Inch Jumbo Filter , 20 Inch Spun Filter"),
    ("mattress, bedsheet", "LRB MATTRESS 50 MM, 120 KG PER CUBIC METER"),
    ("mattress", "Mechanically Woven, DoubleTwisted, Hexagonal Wire Mesh Gabions, Revet Mattresses"),
    ("surgical gloves, face mask", "Super Micro Surgical Instruments"),
    ("surgical gloves", "Boxing Gloves 10 Ozs"),
    ("desktop computer", "Desktop Trays or Organizers (V2) (Q4)"),
    ("desktop computer", "DESKTOP HIGH-VOLTAGE POWER SUPPLY MODULE"),
    ("desktop computer", "COMPUTER LAPTOP"),
    ("uniform", "Khaki Uniform Cloth Material (NLC India) (Q3)"),
    ("laptop", "Laptop Bags (Q2)"),
])
def test_look_alikes_found_in_the_night_review_stay_out(sells, item):
    assert not P.fits(P.match(P.from_profile({"sells": sells}), item))


@pytest.mark.parametrize("sells,item", [
    ("desktop computer", "Desktop i7 16GB"), ("desktop computer", "All in One Desktop"),
    ("surgical gloves", "Surgical Gloves Sterile"), ("surgical gloves", "GLOVES SURGICAL 7 1/2"),
    ("mattress", "Mattress Foam 4 inch"), ("uniform, trousers, shirt", "Trouser Khaki"),
    ("water purifier", "Water Purifier (RO+UV)"), ("laptop computer", "Laptop - Notebook (Q2)"),
    ("housekeeping chemicals, floor cleaner, toilet cleaner",
     "Harpic , Washing powder wheel , Domex toilet cleaner , Broom room cleaner , Floor mop , Naphthalene ball"),
    ("housekeeping services", "Cleaning, Sanitation and Disinfection Service - General Cleaning"),
    ("uniform", "BOYS SHIRT , BOYS PANT , GIRLS KURTA , GIRLS PAIJAMA , Duptta , SOCKS"),
    ("vegetables", "Potato Aaloo , Onion Pyaj , Tomato Tamatar , Garlic Lahsun"),
])
def test_real_bids_found_in_the_night_review_are_shown(sells, item):
    assert P.match(P.from_profile({"sells": sells}), item)["status"] == P.MATCH


def test_a_short_list_mostly_of_other_things_is_one_to_check_first():
    m = P.match(P.from_profile({"sells": "desktop computer"}), "HIGH END DESKTOP PC , HIGH SPEED OCR BASED SCANNER , NAS DEVICE")
    assert m["status"] == P.PARTLY and P.fits(m) and "other things" in m["why"][-1]


def test_housekeeping_goods_are_not_the_cleaning_service():
    firm = P.from_profile({"sells": "housekeeping chemicals"})
    assert P.match(firm, "Cleaning, Sanitation and Disinfection Service - General Cleaning")["status"] == P.NONE


@pytest.mark.parametrize("item", ["", "-", "(Q2)", "123 , 456", "Desktop - (Q2)", "DESKTOP-1 for", "Desktop ,  , ", "of for with",
                                  "Supply, Install, Commission, and Handover a high- performance Desktop Smart ID Card Printer"])
def test_odd_item_text_never_breaks_the_list(item):
    for sells in ("desktop computer", "furniture", "uniform", "laptop, desktop", "desktop computers, laptops, printer cartridges"):
        P.fits(P.match(P.from_profile({"sells": sells}), item))


def test_a_firm_that_writes_stationary_means_stationery():
    firm = P.from_profile({"sells": "stationary, pen, pencil"})
    assert firm[0]["name"] == "stationery"
    assert P.match(firm, "Arch File , Brown Envelop A4 , Brown Tape 2 inch , Box File , Ball pen Reynolds Blue")["status"] == P.MATCH
    assert not P.fits(P.match(firm, "Stationary Storage Type Electric Water Heaters (Geyser) (V3) ISI Marked to IS 2082 (Q2)"))


@pytest.mark.parametrize("text,want", [("ball pens", "ballpen"), ("barcode readers", "barcode-reader"),
                                       ("ro water purifier", "purifier"), ("laptop/notebook", "laptop"),
                                       ("housekeeping chemicals", "cleaning-material"), ("street lights", "streetlight"),
                                       ("s.s. utensils", "stainless-steel")])
def test_phrases_join_with_plurals_and_the_longest_wins(text, want):
    assert want in P._plain(text).split()


def test_cameras_and_printers_that_are_other_things():
    """Night review of real GeM bids: a webcam or DSLR is not a CCTV camera, a 3D printer is not an office printer."""
    cctv = P.from_profile({"sells": "cctv camera, cctv system, ip camera"})
    printers = P.from_profile({"sells": "printer, multifunction printer, toner cartridge"})
    for item in ("Video Conferencing Camera / Web Camera (V2) (Q2)", "DSLR CAMERA"):
        assert not P.fits(P.match(cctv, item)), item
    for item in ("Camera for CCTV System (V3) (Q2)", "IP Bullet 4 MP dual light CCTV Camera"):
        assert P.match(cctv, item)["status"] == P.MATCH, item
    for item in ("Industrial 3D Printer (Q2)", "3D Printer , 3D Printer Cartridge"):
        assert not P.fits(P.match(printers, item)), item
    for item in ("Computer Printer (V2) (Q2)", "Wide Format CAD/GIS Plotter Printer (Q2)", "Toner Cartridge HP 88A"):
        assert P.match(printers, item)["status"] == P.MATCH, item
    it = P.from_profile({"sells": "desktop computers, webcams"})
    assert P.match(it, "Video Conferencing Camera / Web Camera (V2) (Q2)")["status"] == P.MATCH
    three_d = P.from_profile({"sells": "3d printers"})
    assert P.match(three_d, "Industrial 3D Printer (Q2)")["status"] == P.MATCH


def test_ac_as_electric_current_is_not_an_air_conditioner():
    """Night review: "600V AC", "AC Generator Set", "AC harmonic filters" were shown to air-conditioner sellers."""
    ac = P.from_profile({"sells": "air conditioner, split ac, window ac"})
    for item in ("AIR CIRCUIT BREAKER (ACB) , 1600A, 600V AC, 65KA 3 POLE, DRAW OUT TYPE",
                 "Portable Emergency LED Lighting Tower System with AC Generator Set (Q3)",
                 "LAMP IND LED BLUE,240V AC", "Dry type air core filter reactor for AC harmonic filters",
                 "36-40 Watts, LED Street light fitting, Voltage: 230 V AC", "AC/DC power supply"):
        assert not P.fits(P.match(ac, item)), item
    for item in ("2 Ton AC", "1.5-ton air conditioner Split AC", "Split AC with stabiliser"):
        assert P.match(ac, item)["status"] == P.MATCH, item
    assert P.fits(P.match(ac, "AC Stabilizer 4 KVA")) or P.match(ac, "AC Stabilizer 4 KVA")["status"] != P.NONE


def test_metal_file_tool_is_not_an_office_file():
    """Night screen check: "SWISS FILE TRANGULAR 150MM" (a metal hand tool) was in a stationer's calendar."""
    st = P.from_profile({"sells": "stationery, A4 paper, pens, files, toner cartridges"})
    for item in ('SWISS FILE TRANGULAR 150MM (6") CUT NO. 2', "Needle File Set 6 pcs", "Half Round File 10 inch Bastard"):
        assert not P.fits(P.match(st, item)), item
    for item in ("Arch file , Flat file , Tag file", "FLAT FILE", "File Cover"):
        assert P.match(st, item)["status"] == P.MATCH, item


def test_a_cell_that_is_not_a_battery():
    """Night review of UPS and battery bids: lab cells, photo cells and load cells are not battery cells."""
    bat = P.from_profile({"sells": "ups, online ups, ups battery, batteries"})
    for item in ("High-Pressure Hydrate Cell , Entry and Mid Level Desktop Computer", "Photo Cell 230V", "Load cell 50 kg",
                 "Solar cell module"):
        assert not P.fits(P.match(bat, item)), item
    for item in ("Pencil Cell AA", "Lithium coin cell CR2032", "Battery cell AAA"):
        assert P.match(bat, item)["status"] == P.MATCH, item


def test_review_of_ac_and_brand_trailing():
    """An AC supply or AC filter is still an air conditioner item; "anchor" is a product, not only a brand."""
    ac = P.from_profile({"sells": "air conditioner"})
    for item in ("AC Supply and Installation", "AC Filter"):
        assert P.fits(P.match(ac, item)), item
    an = P.from_profile({"sells": "anchor"})
    for item in ("Chemical Anchor", "Wall Anchor"):
        assert P.match(an, item)["score"] == 1.0, item
