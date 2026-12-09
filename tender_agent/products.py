"""What a firm sells, read from its own plain words, and whether a tender asks for it.

No AI model: fixed rules and a word list.

describe(text) reads a description such as
    "We make stainless steel vessels in Ludhiana, about 1,000 units a month.
     Turnover around 2 crore, in business since 2017. Udyam registered."
into products (made or traded), a capacity, and the figures the profile asks for, each
with the words it came from, so the firm can confirm what was understood.

match(products, item_text) says whether a tender item is one of those products by meaning,
not by the same words: "stainless steel vessels" matches "SS Utensils (Patila)" because
SS is stainless steel and a vessel, a utensil and a patila are the same thing. It explains
every match in words, and says "partly" when only the kind of thing agrees (a steel firm
against an aluminium utensil bid).
"""
import functools
import re
from datetime import date

# ---------------------------------------------------------------- the word list

# words that name the same thing on GeM; the first is the name shown
SAME = [
    "utensil vessel cookware bartan handi patila patili degchi kadhai kadai tope bhagona pot frying-pan saucepan kettle",
    "cupboard almirah almira almari wardrobe locker",
    "chair kursi seating",
    "table desk mez",
    "stool",
    "bench",
    "bed cot palang charpai charpoy",
    "mattress gadda",
    "pillow takiya cushion",
    "blanket kambal quilt razai",
    "bedsheet bedspread",
    "towel",
    "rack shelf shelving",
    "computer desktop pc cpu workstation-computer",
    "laptop notebook-computer macbook chromebook ultrabook",
    "printer mfp multifunction",
    "scanner barcode-reader qr-reader",
    "toner cartridge ink",
    "monitor display screen",
    "ups inverter",
    "battery cell",
    "camera",
    "recorder dvr nvr",
    "light luminaire lamp lighting bulb tubelight streetlight floodlight lighting-pole",
    "fan exhaust",
    "heater blower",
    "air-conditioner ac aircon",
    "cooler",
    "purifier ro ro-plant",
    "water-cooler water-dispenser",
    "cable cord electric-wire",
    "guard watchman chowkidar bouncer",
    "gym gymnasium fitness",
    "injection inj",
    "stove burner gas-range cooktop hob chulha bhatti",
    "pipe tube tubing tubular",
    "switchgear mcb mccb rccb elcb breaker isolator",
    "uniform garment apparel clothing dress",
    "trouser pant pants pyjama paijama pajama payjama",
    "kurta kurti", "t-shirt tshirt",  "sweater pullover jersey cardigan", "tie necktie", "socks stocking", "dupatta duptta chunni",
    "shoe footwear boot sandal chappal",
    "bag sack pouch suitcase luggage briefcase",
    "mat carpet rug dari durrie",
    "paper",
    "pen ballpen",
    "register ledger",
    "file folder",
    "detergent soap washing-powder",
    "sanitiser sanitizer disinfectant dettol",
    # housekeeping stores: GeM lists name them by brand
    "potato aloo aaloo alu", "onion pyaj pyaz pyaaz kanda", "tomato tamatar", "garlic lahsun lehsun lasun",
    "ginger adrak adrakh", "coriander dhaniya dhania", "chilli chili mirch mircha mirchi", "lemon nimbu neembu nimboo",
    "spinach palak", "brinjal baingan", "ladyfinger bhindi okra", "radish mooli muli", "peas matar mutter",
    "cauliflower gobhi gobi", "cucumber kheera khira", "pumpkin kaddu", "carrot gajar",
    "toilet-cleaner harpic domex",
    "glass-cleaner colin",
    "air-freshener odonil freshener freshner",
    "dishwash vim prill",
    "handwash",
    "broom jharu jharoo jhadu jhaadu",
    "mop pocha pochha",
    "naphthalene nepthalene naphthelene naphthalin neptholin nepthalin",
    "duster",
    "scrubber",
    "insecticide",
    "garbage-bag",
    "toilet-paper",
    "dustbin",
    "phenyl phenol floor-cleaner lizol phenyle phenayl phynel phynle phenoyl",
    "broom jhadu",
    "mop pocha",
    "glove gloves",
    "mask",
    "syringe",
    "medicine drug pharmaceutical",
    "analyser analyzer",
    "seed beej",
    "fertiliser fertilizer manure nutrient",
    "fodder hay grass straw bhusa silage chaff",
    "vehicle car jeep",
    "tyre tire",
    "drone uav",
    "software application app",
    "furniture",
    "steel-trunk trunk",  # not "box": switch boxes, medicine boxes and pin boxes are not trunks
    "dustbin bin",
    "board signboard",
    "tank",
    "ladder",
    "lock padlock",
    "pump pumping motor",
    "generator genset dg",
    "transformer",
    "solar-panel solar-module pv-module",
    "safe strongbox",
]

# phrases that are one word: matched before words are split; the abbreviations GeM uses go here too
PHRASES = {
    "stainless steel": "stainless-steel", "s.s.": "stainless-steel", "ss": "stainless-steel",
    "mild steel": "mild-steel", "m.s.": "mild-steel", "ms": "mild-steel",
    "galvanised iron": "galvanised-iron", "galvanized iron": "galvanised-iron", "gi": "galvanised-iron",
    "cast iron": "cast-iron", "air conditioner": "air-conditioner", "air conditioning": "air-conditioner",
    "solar panel": "solar-panel", "solar module": "solar-module", "pv module": "pv-module",
    "washing powder": "washing-powder", "floor cleaner": "floor-cleaner", "steel trunk": "steel-trunk",
    "surface cleaner": "floor-cleaner", "floor cleaning liquid": "floor-cleaner", "toilet cleaner": "toilet-cleaner",
    "tilet cleaner": "toilet-cleaner", "toilet cleaning": "toilet-cleaner", "tile cleaner": "toilet-cleaner",
    "urinal cleaner": "toilet-cleaner", "glass cleaner": "glass-cleaner", "air freshener": "air-freshener",
    "air freshner": "air-freshener", "room freshener": "air-freshener", "room freshner": "air-freshener",
    "bathroom freshener": "air-freshener", "hand wash": "handwash", "hand-wash": "handwash", "dish wash": "dishwash",
    "dishwash bar": "dishwash", "dish washing": "dishwash", "dishwashing": "dishwash", "naphthalene ball": "naphthalene",
    "nepthalene ball": "naphthalene", "urinal ball": "naphthalene", "urinal cube": "naphthalene",
    "bleaching powder": "bleaching-powder", "garbage bag": "garbage-bag", "garbage cover": "garbage-bag",
    "bin bag": "garbage-bag", "gash bag": "garbage-bag", "dustbin bag": "garbage-bag", "toilet paper": "toilet-paper",
    "toilet roll": "toilet-paper", "tissue roll": "toilet-paper", "dust bin": "dustbin", "scrub pad": "scrubber",
    "mosquito spray": "insecticide", "cockroach spray": "insecticide", "insect spray": "insecticide",
    "hit spray": "insecticide", "black hit": "insecticide", "red hit": "insecticide", "floor wiper": "floor-wiper",
    "housekeeping chemical": "cleaning-material", "housekeeping item": "cleaning-material", "housekeeping material": "cleaning-material",
    "housekeeping supplies": "cleaning-material", "housekeeping product": "cleaning-material", "housekeeping consumable": "cleaning-material",
    "housekeeping store": "cleaning-material", "cleaning material": "cleaning-material", "cleaning item": "cleaning-material",
    "cleaning chemical": "cleaning-material", "cleaning supplies": "cleaning-material", "cleaning product": "cleaning-material",
    "cleaning consumable": "cleaning-material", "cleaning store": "cleaning-material", "cleaning agent": "cleaning-material",
    "water purifier": "purifier", "ro plant": "purifier", "notebook computer": "notebook-computer",
    "diesel generator": "generator", "street light": "streetlight", "flood light": "floodlight",
    "tube light": "tubelight", "ball pen": "ballpen", "sign board": "signboard",
    # a "pen" or "marker" that is not for writing, a "notebook" that is a laptop
    "insulin pen": "insulin-pen", "pen needle": "pen-needle", "pen needles": "pen-needle", "pen injector": "pen-injector",
    "prefilled pen": "pen-injector", "pre-filled pen": "pen-injector", "pen torch": "pen-torch", "pen light": "pen-torch",
    "pen drive": "pen-drive", "pendrive": "pen-drive", "pen tablet": "pen-tablet", "stylus pen": "pen-tablet",
    # cameras that are not CCTV, printers that are not office printers
    "web camera": "webcam", "web cam": "webcam", "web-camera": "webcam", "video conferencing camera": "webcam",
    "video conference camera": "webcam", "vc camera": "webcam", "conference camera": "webcam",
    "dslr camera": "photo-camera", "dslr": "photo-camera", "digital camera": "photo-camera", "mirrorless camera": "photo-camera",
    "still camera": "photo-camera", "camcorder": "photo-camera", "handycam": "photo-camera",
    # a "cell" that is not a battery cell
    "photo cell": "photocell", "photo-cell": "photocell", "photoelectric cell": "photocell", "load cell": "load-cell",
    "solar cell": "solar-cell", "fuel cell": "fuel-cell", "hydrate cell": "lab-cell", "pressure cell": "lab-cell",
    "flow cell": "lab-cell", "conductivity cell": "lab-cell", "electrochemical cell": "lab-cell", "measuring cell": "lab-cell",
    "closed cell": "closed-cell", "open cell": "closed-cell", "cell culture": "cell-culture", "management cell": "office-cell",
    "mgt cell": "office-cell", "planning cell": "office-cell", "nodal cell": "office-cell", "grievance cell": "office-cell",
    # a "file" that is a metal hand tool, not an office file
    "swiss file": "file-tool", "needle file": "file-tool", "half round file": "file-tool", "half-round file": "file-tool",
    "triangular file": "file-tool", "trangular file": "file-tool", "triangle file": "file-tool", "bastard file": "file-tool",
    "rasp file": "file-tool", "second cut file": "file-tool", "smooth cut file": "file-tool", "warding file": "file-tool",
    "mill file": "file-tool", "saw file": "file-tool", "knife file": "file-tool", "file tool": "file-tool",
    "swiss files": "file-tool", "needle files": "file-tool",
    "3d printer": "3d-printer", "3d printing machine": "3d-printer", "3-d printer": "3d-printer",
    "3d printer cartridge": "3d-printer-filament", "3d printer filament": "3d-printer-filament",
    "3d printing filament": "3d-printer-filament", "pla filament": "3d-printer-filament", "abs filament": "3d-printer-filament",
    "3d printer resin": "3d-printer-filament",
    "cone marker": "marker-cone", "marker cone": "marker-cone", "marker cones": "marker-cone", "field marker": "marker-cone",
    "laptop/notebook": "laptop", "laptop / notebook": "laptop", "notebook/laptop": "laptop", "notebook / laptop": "laptop",
    "laptop notebook": "laptop", "notebook pc": "notebook-computer", "notebook laptop": "laptop",
    "water filter": "water-filter", "water separator": "water-separator", "water pump": "water-pump",
    "fuel water separator": "water-separator", "water purification": "purifier", "ro system": "purifier",
    "ro unit": "purifier", "uv purifier": "purifier", "drinking water purifier": "purifier", "ro water purifier": "purifier",
    "water cooler": "water-cooler", "water dispenser": "water-dispenser", "water dispensor": "water-dispenser",
    "air cooler": "air-cooler", "desert cooler": "air-cooler", "room cooler": "air-cooler",
    "lrb mattress": "insulation-mattress", "resin bonded mattress": "insulation-mattress",
    "resin bonded matress": "insulation-mattress", "insulation mattress": "insulation-mattress",
    "rockwool mattress": "insulation-mattress", "revet mattress": "gabion", "gabion mattress": "gabion",
    "surgical instrument": "surgical-instrument", "surgical instruments set": "surgical-instrument",
    "boxing glove": "boxing-glove", "punching bag glove": "boxing-glove", "punching glove": "boxing-glove",
    "extinguishing system": "fire-suppression-system", "fire suppression system": "fire-suppression-system",
    "bed sheet": "bedsheet", "bed cover": "bedsheet", "bed spread": "bedsheet",
    "use and throw": "use-and-throw",
    "cartridge filter": "water-filter", "filter cartridge": "water-filter", "cartridge type": "cartridge-type",
    "gas cartridge": "gas-cartridge",
    "file cover": "file", "file folder": "file", "glue stick": "glue", "gum stick": "glue", "fevistick": "glue",
    # on GeM "housekeeping" is the cleaning work; its goods are named ("housekeeping chemicals", above)
    "housekeeping": "cleaning service", "house keeping": "cleaning service",
    "laptop computer": "laptop", "laptop pc": "laptop", "portable computer": "laptop",
    "personal computer": "computer", "all in one": "computer",
    "barcode reader": "barcode-reader", "qr code reader": "qr-reader", "qr reader": "qr-reader",
    "endodontic files": "endodontic-file", "k file": "endodontic-file", "k files": "endodontic-file",
    "c plus file": "endodontic-file", "hand file": "hand-file", "hand files": "hand-file",
    "ethernet cable": "network-cable", "ethernet cables": "network-cable", "lan cable": "network-cable",
    "network cable": "network-cable", "cat6 cable": "network-cable", "cat 6 cable": "network-cable",
    "patch cord": "network-cable", "patch cords": "network-cable", "hdmi cable": "av-cable", "vga cable": "av-cable",
    "fibre optic cable": "optical-cable", "fiber optic cable": "optical-cable", "optical fibre cable": "optical-cable",
    "cables, converters and adapters": "computer-cable", "usb cable": "computer-cable",
    "computer paper": "paper", "computer stationery": "paper", "scissor lift tables": "scissor-lift", "scissor lift table": "scissor-lift", "scissor lift": "scissor-lift",
    "security services": "security guard services", "security service": "security guard service", "lift tables": "lift-table",
    "lift table": "lift-table", "a. i. straw": "semen-straw", "a.i. straw": "semen-straw", "ai straw": "semen-straw",
    "semen straw": "semen-straw", "semen straws": "semen-straw", "mobile phone": "mobile-phone", "smart phone": "mobile-phone",
    "tread mill": "treadmill", "cross trainer": "cross-trainer", "cross-trainer": "cross-trainer",
    "exercise ball": "exercise-ball", "swiss ball": "exercise-ball", "gym ball": "exercise-ball",
    "resistance band": "resistance-band", "exercise band": "resistance-band", "stair climber": "stair-climber",
    "leg press": "leg-press", "chest press": "chest-press", "shoulder press": "shoulder-press",
    "lat pull down": "lat-pulldown", "lat pulldown": "lat-pulldown", "air walker": "air-walker",
    "multi station": "multi-station", "multi gym": "multi-station", "gym station": "multi-station",
    "pull up bar": "pull-up-bar", "vertical rope": "gym-rope", "tmt steel bars": "tmt-bar", "tmt bars": "tmt-bar", "tmt bar": "tmt-bar",
    "deformed steel bars": "tmt-bar", "deformed bars": "tmt-bar", "hsd bars": "tmt-bar", "rebars": "tmt-bar", "rebar": "tmt-bar",
    "computer workstation": "workstation-computer", "computer workstations": "workstation-computer",
    "h file": "endodontic-file", "h files": "endodontic-file", "rotary file": "endodontic-file", "rotary files": "endodontic-file",
    "kto files": "endodontic-file", "protaper": "endodontic-file", "articulating paper": "articulating-paper", "suction tube": "medical-tube", "feeding tube": "medical-tube",
    "ryles tube": "medical-tube", "rt tube": "medical-tube", "ryle's tube": "medical-tube", "toilet paper": "toilet-roll",
    "toilet roll": "toilet-roll", "paper napkin": "napkin", "tissue paper": "tissue", "abrasive paper": "sandpaper",
    "emery paper": "sandpaper", "sand paper": "sandpaper", "shorts kneaders": "shorts", "naphthalene ball": "naphthalene",
    "naphthalene balls": "naphthalene", "weight plates": "weight-plate", "weight plate": "weight-plate", "horizontal rope": "gym-rope", "horizetal rope": "gym-rope",
    "battle rope": "gym-rope", "climbing rope": "gym-rope", "mat table": "exercise-table", "sit up bench": "sit-up-bench", "situp bench": "sit-up-bench",
    "foam roller": "foam-roller", "cable crossover": "cable-crossover", "horse rider": "horse-rider",
    "cable cross over": "cable-crossover", "functional trainer": "functional-trainer", "multifunctional trainer": "functional-trainer",
    "smith machine": "smith-machine", "lat pull": "lat-pulldown", "high lat": "lat-pulldown", "d lat": "lat-pulldown",
    "leg extension": "leg-extension", "leg curl": "leg-curl", "biceps curl": "biceps-curl", "bicep curl": "biceps-curl",
    "preacher curl": "biceps-curl", "lateral raise": "lateral-raise", "deltoid raise": "lateral-raise", "deltoid fly": "pec-fly",
    "pec fly": "pec-fly", "pec deck": "pec-fly", "pec dec": "pec-fly", "rowing pulley": "rower", "rowing machine": "rower",
    "olympic bar": "olympic-bar", "olympic bar rod": "olympic-bar", "curl bar": "olympic-bar", "ez bar": "olympic-bar",
    "trap bar": "olympic-bar", "trapbar": "olympic-bar", "gym bench": "gym-bench", "flat bench": "gym-bench",
    "incline bench": "gym-bench", "decline bench": "gym-bench", "adjustable bench": "gym-bench", "olympic flat bench": "gym-bench",
    "olympic incline bench": "gym-bench", "multi adjustable bench": "gym-bench", "dumbbells": "dumbbell", "dumbells": "dumbbell",
    "dumbell": "dumbbell", "dembbell": "dumbbell", "bumbell": "dumbbell", "rubber plates": "weight-plate",
    "rubberised plates": "weight-plate", "rubberized plates": "weight-plate", "bumper plates": "weight-plate",
    "skipping rope": "gym-rope", "dip stand": "dip-stand", "dip station": "dip-stand", "chin up bar": "pull-up-bar",
    "chinups": "pull-up-bar", "chin ups": "pull-up-bar", "static cycle": "exercise-bike", "exercise cycle": "exercise-bike",
    "exercise bike": "exercise-bike", "spin bike": "exercise-bike", "spinning bike": "exercise-bike", "upright bike": "exercise-bike",
    "recumbent bike": "exercise-bike", "magnetic bike": "exercise-bike", "medicine ball": "exercise-ball", "mudgar": "mudgar",
    "multi press": "multi-station", "multi-gym": "multi-station", "outdoor gym": "multi-station", "open gym": "multi-station",
    "olympic bench": "gym-bench", "preacher curl bench": "gym-bench", "multifunctional bench": "gym-bench",
    "multi functional bench": "gym-bench", "dumbbell rack": "dumbbell-rack", "dumbbells rack": "dumbbell-rack",
    # look-alikes of furniture: the rack of a network, the cabinet of a lab, the workstation that is a computer
    "network rack": "network-rack", "networking rack": "network-rack", "server rack": "network-rack", "nvr rack": "network-rack",
    "networking/server rack": "network-rack", "data rack": "network-rack", "wall mount rack": "network-rack",
    **{f"{n}u rack": "network-rack" for n in (2, 3, 4, 6, 9, 12, 15, 18, 20, 22, 24, 27, 32, 36, 42, 45, 47)},
    **{f"{n} u rack": "network-rack" for n in (4, 6, 9, 12, 15, 18, 22, 24, 27, 32, 36, 42, 45)},
    "rack for ups": "ups-rack", "racks for ups": "ups-rack", "ups rack": "ups-rack", "battery rack": "ups-rack",
    "charging rack": "charging-rack", "bio safety cabinet": "biosafety-cabinet", "biosafety cabinet": "biosafety-cabinet",
    "biological safety cabinet": "biosafety-cabinet", "laminar air flow": "laminar-flow", "laminar flow": "laminar-flow",
    "design workstation": "workstation-computer", "graphics workstation": "workstation-computer",
    "cad workstation": "workstation-computer", "high end workstation": "workstation-computer", "pcr workstation": "pcr-workstation",
    "wheel chair": "wheelchair", "commode chair": "commode-chair", "dental chair": "dental-chair", "quadriceps chair": "physio-equipment",
    "tilt table": "physio-equipment", "treatment table": "physio-equipment", "examination table": "examination-table",
    "labour table": "labour-table", "delivery table": "labour-table", "air hockey table": "game-table",
    "football table": "game-table", "foosball table": "game-table", "table tennis table": "game-table", "tt table": "game-table",
    "pool table": "game-table", "billiards table": "game-table", "billiard table": "game-table", "snooker table": "game-table",
    "ironing table": "ironing-table", "vacuum table": "vacuum-table",
    "side board": "sideboard", "book case": "bookcase", "book cases": "bookcase", "book shelf": "bookcase",
    "book shelves": "bookcase", "hat stand": "hat-stand", "shoe rack": "shoe-rack", "rack shoe": "shoe-rack",
    "kettle bell": "kettlebell", "dumbbell weight": "dumbbell", "dumbbell weights": "dumbbell", "squat rack": "squat-rack", "power rack": "squat-rack", "hack squat": "squat-rack",
    "bp apparatus": "bp-apparatus", "blood pressure monitor": "bp-apparatus", "multipara monitor": "patient-monitor",
    "multi para monitor": "patient-monitor", "patient monitor": "patient-monitor", "ot table": "operating-table",
    "ot light": "ot-light", "ot lights": "ot-light", "surgical blade": "scalpel", "surgical blades": "scalpel",
    "spinal needle": "spinal-needle", "biopsy punch": "biopsy-punch", "infusion pump": "infusion-pump",
    "syringe pump": "syringe-pump", "oxygen concentrator": "oxygen-concentrator", "normal saline": "saline",
    "ringer lactate": "ringer-lactate", "adhesive plaster": "surgical-tape", "surgical tape": "surgical-tape",
    "gel pen": "gelpen", "box file": "boxfile", "stamp pad": "stamp-pad", "sticky note": "sticky-note",
    "sticky notes": "sticky-note", "binder clip": "binder-clip", "binder clips": "binder-clip",
    "endodontic file": "endodontic-file", "et tube": "endotracheal-tube",
    "et tubes": "endotracheal-tube", "endotracheal tube": "endotracheal-tube", "computer based": "computer-based",
    "positive plates": "battery-plate", "positive plate": "battery-plate", "negative plates": "battery-plate",
    "tubular plates": "battery-plate", "plante plates": "battery-plate",
    "ms office": "ms-office", "operating table": "operating-table", "syringe destroyer": "syringe-destroyer",
    "needle destroyer": "syringe-destroyer", "lightning pole": "lighting-pole", "lighting pole": "lighting-pole",
    "seed grader": "seed-grader", "watch and ward": "watchman", "gas range": "gas-range", "bain marie": "bain-marie", "table top": "tabletop", "electric wire": "electric-wire", "electrical wire": "electric-wire",
    "copper wire": "electric-wire", "house wire": "electric-wire", "house wiring": "electric-wire", "pvc wire": "electric-wire",
    "insulated wire": "electric-wire", "frls wire": "electric-wire", "frsl wire": "electric-wire", "frying pan": "frying-pan", "sauce pan": "saucepan", "pressure cooker": "cooker", "edible oil": "edible-oil", "cooking oil": "edible-oil", "seed drill": "seed-drill", "x ray": "x-ray",
}

# a broader word covers the narrower ones: "office furniture" sells chairs
BROADER = {
    "furniture": "chair table cupboard rack bed stool bench sofa workstation cabinet steel-trunk teapoy sideboard bookcase "
                 "trestle hat-stand shoe-rack",
    "electrical": "cable electric-wire switch switchgear light fan ups battery transformer generator",
    "stationery": "paper pen register file envelope marker gelpen boxfile whitener stapler staple punch notebook notepad "
                  "folder eraser pencil sharpener glue stamp-pad highlighter binder-clip sticky-note diary",
    "it": "computer laptop printer monitor ups toner software pen-drive pen-tablet webcam",
    "telecom": "mobile-phone telephone walkie-talkie",
    "network": "network-cable switch router optical-cable network-rack",
    "gym": "treadmill cross-trainer elliptical bike cycle dumbbell barbell kettlebell leg-press chest-press shoulder-press "
           "lat-pulldown air-walker multi-station stair-climber stepper rower exercise-ball resistance-band pull-up-bar "
           "sit-up-bench foam-roller cable-crossover horse-rider gym-rope exercise-table weight-plate functional-trainer "
           "smith-machine leg-extension leg-curl biceps-curl lateral-raise pec-fly olympic-bar gym-bench dip-stand "
           "exercise-bike mudgar gada squat-rack dumbbell-rack",
    "kitchen": "utensil stove cooker steamer kneader kneading-machine grinding-machine slicing-machine peeling-machine "
               "fryer oven tandoor chimney dishwasher bain-marie",
    "utensil": "spoon ladle chamcha karchi karchhi thali katori plate tumbler jug lid strainer tiffin parat tawa "
               "griddle cooker crockery cutlery",
    "security": "camera recorder lock",
    "cleaning-material": "detergent sanitiser phenyl broom mop toilet-cleaner floor-cleaner glass-cleaner air-freshener "
                         "dishwash handwash naphthalene duster scrubber bleaching-powder insecticide garbage-bag toilet-paper "
                         "dustbin floor-wiper washing-powder",
    "cleaning": "detergent sanitiser phenyl broom mop toilet-cleaner floor-cleaner glass-cleaner air-freshener dishwash "
                "handwash naphthalene duster scrubber bleaching-powder insecticide garbage-bag toilet-paper dustbin "
                "floor-wiper washing-powder",
    "appliance": "air-cooler water-cooler refrigerator washing-machine microwave geyser television iron mixer-grinder "
                 "induction-cooktop",
    "uniform": "shirt trouser kurta salwar kameez dupatta skirt blazer sweater tie belt socks cap tracksuit jacket coat "
               "frock tunic t-shirt",
    "linen": "bedsheet towel blanket pillow",
    "textile": "uniform bedsheet towel blanket",
    "medical": "analyser ophthalmoscope operating-table hemoglobinometer syringe-destroyer ecg defibrillator ventilator "
               "oximeter stethoscope sphygmomanometer autoclave microscope centrifuge x-ray ultrasound nebuliser nebulizer "
               "glucometer thermometer wheelchair stretcher endoscope dialysis incubator bronchoscope laryngoscope "
               "patient-monitor bp-apparatus ot-light infusion-pump syringe-pump oxygen-concentrator diathermy suction "
               "nebulizer haemoglobinometer commode-chair dental-chair physio-equipment examination-table labour-table "
               "biosafety-cabinet laminar-flow pcr-workstation insulin-pen pen-needle pen-injector pen-torch",
    "surgical": "scalpel forceps scissors retractor clamp suture glove mask spinal-needle biopsy-punch catheter cannula "
                "drape gown bandage gauze surgical-tape syringe",
    "injection": "dextrose saline ringer-lactate mannitol isolyte",
    "farm": "tractor harvester reaper binder thresher cultivator rotavator seed-drill sprayer seed-grader tiller plough",
    "agricultural": "tractor harvester reaper binder thresher cultivator rotavator seed-drill sprayer seed-grader tiller plough "
                    "seed fertiliser",
    "food": "jaggery rice wheat flour atta dal pulse sugar edible-oil ghee honey spice tea biscuit milk vegetable fruit "
            "potato onion tomato garlic chilli coriander ginger lemon cabbage cauliflower brinjal ladyfinger okra spinach "
            "radish carrot cucumber pumpkin peas banana apple orange paneer curd egg chicken mutton fish bread",
    "sport": "mat ball football volleyball basketball handball net bat racket shuttlecock dumbbell trampoline goalpost "
             "hockey carrom chess javelin discus game-table marker-cone boxing-glove",
    "vegetable": "potato onion tomato garlic chilli coriander ginger lemon cabbage cauliflower brinjal ladyfinger okra "
                 "spinach radish carrot cucumber pumpkin peas",
    "fruit": "banana apple orange mango grape papaya pomegranate guava watermelon",
    "laboratory": "media agar reagent glassware chemical",
    "construction": "tmt-bar cement brick aggregate sand",
}
# words that name a kind of thing, not a thing: in "sports equipment" the word before says what
GENERIC = {"equipment", "equipments", "machinery", "machine", "machines", "instrument", "instruments", "device", "devices",
           "item", "items", "goods", "product", "products", "accessory", "accessories", "system", "systems", "unit", "set",
           "assembly", "solution", "solutions", "appliance", "appliances", "material", "materials", "supplies", "consumable",
           "consumables"}

MATERIALS = {"stainless-steel", "mild-steel", "steel", "aluminium", "aluminum", "wood", "wooden", "plastic", "iron",
             "galvanised-iron", "cast-iron", "brass", "copper", "glass", "frp", "pvc", "hdpe", "cotton", "polyester",
             "leather", "rubber", "ceramic", "teak", "plywood", "bamboo", "jute", "khadi", "woollen", "wool", "nylon"}

# a bid for work on a product, not for the product
SERVICE = {"amc", "cmc", "camc", "maintenance", "repair", "servicing", "service", "services", "hiring", "manpower",
           "outsourcing", "rental", "contract", "upkeep", "overhaul", "leasing", "lease"}
# work that is itself the thing sold: a firm that names one of these sells a service, not goods
SERVICE_NOUNS = {"housekeeping", "sanitation", "disinfection", "guard", "guarding", "watchman", "accountant", "accounting",
                 "audit", "auditing", "advisory", "consultancy", "consulting", "consultant", "taxation", "catering",
                 "cab", "taxi", "courier", "transportation", "pest-control", "fumigation", "cleaning-service"}
# the work words a service firm puts around the thing it works on: "repair of", "AMC for", "... maintenance"
_WORK = {"amc", "cmc", "camc", "maintenance", "repair", "repairs", "servicing", "service", "services", "hiring", "hire",
         "outsourcing", "rental", "upkeep", "overhaul", "contract", "annual", "comprehensive", "supply", "providing"}


_SUPPLY = re.compile(r"\b(?:supply|supplying|procure|procurement|purchase|purchasing|installation|installing)\b")
_WORK_SAID = re.compile(r"\b(?:manpower|outsourcing|housekeeping|operation|maintenance|amc|cmc|camc|repair|repairing|"
                        r"overhauling|hiring|hire|rental|o\s?&\s?m|onm|services? of|appointment|agency|cleaning service|"
                        r"cleaning of|mechani[sz]ed cleaning|sweeping|mopping|rag picking|desilting|scavenging)\b")


@functools.lru_cache(maxsize=300000)
def is_service(item):
    """"AMC of CCTV cameras", "Hiring of ...": work on a product, named before "of" or "for".
    GeM's "Custom Bid for Services" and "Facility Management Services - LumpSum Based" also carry plain
    purchases ("Supply of stationery"): those are goods."""
    p = _plain(item)
    m = re.match(r"\s*custom bid for services?\b(.*)", p) or re.match(r"\s*facility management services?\s*-\s*lump\s?sum based\b(.*)", p)
    if m:
        detail = m.group(1)
        first = head(re.split(r"[;,]", detail.strip(" -"))[0])
        # "Supply of ...", "Supply and installation of ...", or plainly goods ("Stationery For Election")
        goods = _SUPPLY.search(detail) or (first and (first in _UNDER or first in BROADER))
        return not (goods and not _WORK_SAID.search(detail))
    first = re.split(r"\b(?:of|for)\b|\s-\s|\(", p)[0]
    return any(singular(w) in SERVICE or w in SERVICE for w in re.findall(r"[a-z]+", first))

STOP = set("""a an the of for and or to in on by as at per with from into its their our your
type size sizes set item items supply supplies supplied product products material materials goods
make model grade quality standard conforming conform marked isi bis is as per various all kind
kinds good high best new other others misc miscellaneous etc no nos number q1 q2 q3 q4 v1 v2 v3 v4 v5 v6
pac only bid custom spec specification specifications description
kg kgs gm gms mm cm mtr mtrs ltr ltrs litre litres ml size thick thk dia pcs""".split())

# what a modifier says about use, not about the thing: "office chair" is still a chair
WEAK = set("""office hospital school college kitchen domestic household home industrial commercial heavy duty
premium standard general purpose regular normal small medium large big mini portable fixed
government govt institutional hostel electrical electronic loose bundle bulk packed""".split())

EDITION = {"pro", "plus", "professional", "premium", "std", "standard", "edition", "version", "enterprise", "ultimate",
           "home", "basic", "academic", "license", "licence", "licenses", "licences", "subscription", "renewal"}

KEEP_S = {"glass", "gas", "bus", "series", "lens", "chassis", "analysis", "news", "goods", "gloves", "mattress",
          "compass", "brass", "grass", "class", "canvas", "cutlass", "boss", "press", "access", "ups", "ms", "ss",
          "harness", "process", "status", "apparatus", "plus", "virus", "campus", "census", "abacus", "gps"}

_CANON = {}
for _line in SAME:
    _words = _line.split()
    for _w in _words:
        _CANON[_w] = _words[0]
_UNDER = {}
for _wide, _line in BROADER.items():
    for _w in _line.split():
        _UNDER.setdefault(_w, set()).add(_wide)


def singular(w):
    if len(w) <= 3 or w in KEEP_S or not w.endswith("s") or w.endswith("ss") or w.endswith("us") or w.endswith("is"):
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if re.search(r"(?:ch|sh|x|zz|ss)es$", w):
        return w[:-2]
    return w[:-1]


def canon(w):
    """One name for every word that means the same thing."""
    w = singular(w)
    return _CANON.get(w, w)


_PHRASE_RE = None


def _trie_re(words):
    """One pattern for many literal phrases, shaped as a tree ("ball pen|ball point" -> "ball (?:pen|point)"),
    so a line is scanned once and not tried against every phrase at every place."""
    tree = {}
    for w in words:
        node = tree
        for ch in w:
            node = node.setdefault(ch, {})
        node[""] = True

    def build(node):
        alts, end = [], "" in node
        for ch in sorted(k for k in node if k):
            alts.append(re.escape(ch) + build(node[ch]))
        if not alts:
            return ""
        body = alts[0] if len(alts) == 1 and not end else "(?:" + "|".join(alts) + ")"
        return body + ("?" if end and alts else "")
    return build(tree)


def _phrase_re():
    """Every known phrase in one pattern, so a line is read once and not once per phrase. A phrase of
    more than four letters may end in s or es ("barcode readers", "street lights"); the longest one wins."""
    global _PHRASE_RE
    if _PHRASE_RE is None:
        forms = {}
        for phrase, one in PHRASES.items():
            forms.setdefault(phrase, one)
        for phrase, one in PHRASES.items():
            if len(phrase) > 4:
                for end in ("s", "es"):
                    forms.setdefault(phrase + end, one)
        _PHRASE_RE = (re.compile(r"(?<![\w.])(" + _trie_re(forms) + r")(?![\w])"), forms)
    return _PHRASE_RE


def _one(m):
    return " " + _phrase_re()[1][m.group(1)] + " "


@functools.lru_cache(maxsize=300000)
def _plain(text):
    """Lower case, GeM's tags dropped, the known phrases joined."""
    t = str(text or "").lower()
    t = re.sub(r"\((?:v|q)\d\)|\(\s*pac only\s*\)", " ", t)
    t = re.sub(r"\b(?:conforming|as per|confirming)\b.*?(?=,|$)", " ", t)  # "Conforming To IS 10322 (Part 5)"
    t = re.sub(r"\bis\s*[:-]?\s*\d{2,5}\b(?:\s*\(part[^)]*\))?", " ", t)  # IS 12640 (Part 1)
    t = t.replace("&", " and ")
    # "600V AC", "230 V AC", "AC/DC", "AC generator": the electric current, not an air conditioner
    t = re.sub(r"(\d\s*(?:v|volts?|kv)\s*,?\s*)ac\b", r"\1 alternating-current", t)
    t = re.sub(r"\bac\s*(?=/\s*dc\b|-\s*dc\b|dc\b|(?:generator|motor|drive|harmonic|mains|input|output|voltage|"
               r"current|circuit|contactor|coupled|tig|welding|servo|adapter|adaptor|ammeter|voltmeter|"
               r"capacitor|fuse|relay|reactor|solenoid)s?\b)", " alternating-current ", t)
    return _phrase_re()[0].sub(_one, t)


def words(text):
    """Content words, each in its one name."""
    return list(_words(str(text or "")))


@functools.lru_cache(maxsize=300000)
def _words(text):
    out = []
    for w in re.findall(r"[a-z][a-z0-9-]*[a-z0-9]|[a-z]", _plain(text)):
        if w in STOP or len(w) < 2:
            continue
        out.append(canon(w))
    return tuple(out)


@functools.lru_cache(maxsize=300000)
def head(text):
    """The thing a phrase names: the last word before "for", "of", "with" or a bracket.
    "Camera for CCTV System" -> camera; "SS Utensils (Patila)" -> utensil."""
    t = _plain(text)
    # GeM's catch-all headings name no thing: "Facility Management Services - LumpSum Based - Supply of ..."
    t = re.sub(r"^\s*(?:custom bid for (?:services?|goods)|facility management services?\s*-\s*lump\s?sum based)\s*-\s*", "", t)
    t = re.split(r"\(|\s-\s|,|;", t)[0]
    # "Supply of utensils / crockeries": the thing comes after the verb
    t = re.split(r"\s/|/\s", t)[0]  # "utensils/ crockeries": the first thing named
    t = re.sub(r"^\s*(?:r?rate contract (?:for\s+)?)?(?:tender\s+for\s+)?(?:procure and supply|procurement and supply|supply|procurement|procure|purchase|providing|"
               r"provision|supply and installation|supply installation)\s+(?:of\s+)?(?:various\s+)?", "", t)
    part = re.split(r"\b(?:for|of|with|used in|suitable)\b", t)[0]
    # "Steel Bars and Wires", "Cells and Batteries": the first thing named, when it is plainly a thing (plural)
    if " and " in part:
        left = [w for w in re.findall(r"[a-z][a-z0-9-]*[a-z0-9]", part.split(" and ")[0]) if w not in STOP]
        if left and (left[-1].endswith("s") and not left[-1].endswith("ss") or canon(left[-1]) in _UNDER):
            part = part.split(" and ")[0]
    ws = [w for w in re.findall(r"[a-z][a-z0-9-]*[a-z0-9]|[a-z]", part) if w not in STOP and len(w) > 1]
    if not ws:
        ws = [w for w in re.findall(r"[a-z][a-z0-9-]*[a-z0-9]", t) if w not in STOP]
    if not ws:
        return None
    # "sports equipment" names sports goods, "security guard services" a guard service: the word before says what
    while len(ws) > 1 and (ws[-1] in GENERIC or singular(ws[-1]) in GENERIC or (ws[-1] in ("service", "services") and ws[-2] not in SERVICE)):
        ws = ws[:-1]
    # "MS Office 2024 Professional Plus", "Windows 11 Pro": an edition or a year after the thing;
    # "Ball Pen Blue", "Register 200 Pages", "Paper A4 Ream": a colour, a size or a unit after it
    while len(ws) > 1 and (ws[-1] in EDITION or ws[-1] in _TRAIL or re.fullmatch(r"\d[\w.]*", ws[-1])):
        ws = ws[:-2] if len(ws) > 2 and ws[-1] in _COLOURS and ws[-2] in ("light", "dark", "navy", "sky", "royal") else ws[:-1]
    # "Pelleting Machine", "Cutting Machine": a machine, not the thing it works on
    if re.search(r"\b[a-z]+ing\s+(?:machine|machines|plant)\b", part) and ws[-1].endswith("ing") and ws[-1] not in SERVICE:
        return f"{ws[-1]}-machine"
    # "DESKTOP INTEL CORE I7 13TH GEN": a spec trails the thing; take the last word that names a known thing
    known = [w for w in ws if canon(w) in _UNDER]
    if known and canon(ws[-1]) not in _UNDER and re.search(r"\d", " ".join(ws[ws.index(known[-1]):])):
        return canon(known[-1])
    # "Chair Dining JCOs", "Table Writing", "Almirah Steel Medium": store lists name the furniture first
    if (len(ws) > 1 and canon(ws[0]) in _NOUN_FIRST and not any(canon(w) in _UNDER for w in ws[1:])
            and not any(singular(w) in _NOT_FURNITURE for w in ws[1:])):
        return canon(ws[0])
    # "AMC of CCTV" names a service; the head is the service word
    return canon(ws[-1])


_COLOURS = {"blue", "black", "red", "green", "white", "yellow", "pink", "orange", "brown", "grey", "gray", "purple", "violet",
            "silver", "golden", "maroon", "khaki", "olive", "beige", "cream", "navy", "colour", "color", "colours", "colors", "multicolour", "multicolor", "transparent"}
_TRAIL = _COLOURS | {"small", "medium", "big", "large", "mini", "jumbo", "xl", "xxl", "xxxl", "size", "sizes", "page", "pages",
                     "pg", "ml", "ltr", "litre", "litres", "liter", "liters", "lit", "gm", "gms", "gram", "grams", "kg", "kgs",
                     "mm", "cm", "inch", "inches", "ft", "feet", "mtr", "meter", "metre", "meters", "metres", "gsm", "gb",
                     "tb", "mb", "pcs", "pc", "nos", "ream", "reams", "rim", "quire", "qr", "a3", "a4", "a5", "aa", "aaa",
                     "pkt", "packet", "pack", "ultra", "based", "sterile", "non-sterile", "disposable", "reusable", "ply",
                     "cotton", "woolen", "woollen", "nylon", "polyester", "nitrile", "latex", "duty",
                     # brands written after the thing: "Ball pen Reynolds", "Pencil Apsara Natraj"
                     "reynolds", "reynold", "pilot", "cello", "linc", "natraj", "apsara", "camlin", "kores", "classmate",
                     "luxor", "montex", "jetter", "butterflow", "buterflow", "faber", "castell", "use-and-throw",
                     "hp", "canon", "epson", "brother", "samsung", "ricoh", "kyocera", "xerox", "dell", "lenovo", "acer",
                     "asus", "lg", "sony", "panasonic", "godrej", "havells", "philips", "bajaj", "usha", "crompton",
                     "syska", "wipro", "polycab", "finolex", "voltas", "bluestar", "daikin", "hitachi",
                     "whirlpool", "kent", "aquaguard", "eureka", "forbes", "dettol", "harpic", "lizol", "make", "brand"}


# "Raw material for furniture", "Tool kit for furniture", "Spare parts of printer": made for the thing, not the thing
_OTHER_THINGS = {"tray", "organiser", "organizer", "photocopier", "cloth", "fabric", "digitizer", "software", "antivirus",
                 "power-supply"}


def _known(w):
    return w in _CANON or w in _CANON.values() or w in _UNDER or w in BROADER or w in _OTHER_THINGS or w in _MADE_FOR


def _describes(ph, item, ih):
    """Is the firm's word only describing the thing named? "Desktop Trays", "Computer Printer", "Uniform Cloth"."""
    if not ih:
        return False
    low = _plain(item)
    if (ph == "computer" and re.search(r"\bdesktop[\s-]+(?!computer|pc|cpu|system|workstation|i\d|core|intel|amd)[a-z]", low)
            and not re.search(r"\b(?:computer|pc|cpu)s?\b", low)):
        return True  # "Desktop Trays", "Desktop based HMI unit": desktop says what size, not that it is a computer
    # only when the word after it names another known thing: "Hay Baled", "Inj Bupivacaine" stay what they are
    if not ih or ih in GENERIC or ih in SERVICE or ih in _TRAIL or ih in ("refill",) or not _known(ih):
        return False
    seq = [w for w in words(re.split(r"\(|,|;|\s-\s|\b(?:for|of|with)\b", _plain(item))[0])
           if w not in _TRAIL and w not in EDITION and w not in GENERIC and not re.fullmatch(r"\d[\w.]*", w)]
    at = [i for i, w in enumerate(seq) if same(ph, w)]
    # every time it comes, another thing follows it: it says what kind, the thing is the next word
    return bool(at) and ih in seq and all(i < len(seq) - 1 and not same(ph, seq[i + 1]) for i in at)


# "Laptop Bag", "Chair Cover", "Mobile Charger": a thing made to go with another thing
_MADE_FOR = {"bag", "cover", "case", "pouch", "sleeve", "skin", "charger", "adapter", "adaptor", "guard", "protector"}
_FOR_IT = {"material", "raw", "kit", "toolkit", "tool", "part", "spare", "accessory", "accessorie", "component", "consumable"}


# furniture a store list names first ("Chair Easy"), and the words after one that make it something else ("Bed Sheet")
_NOUN_FIRST = {"chair", "table", "cupboard", "rack", "bed", "stool", "bench", "sofa", "cabinet", "teapoy", "sideboard",
               "bookcase", "trestle", "steel-trunk", "shoe-rack", "hat-stand", "glove", "mask", "mattress", "pillow",
               "blanket"}
_NOT_FURNITURE = {"sheet", "cover", "cloth", "linen", "spread", "runner", "lamp", "fan", "mat", "tennis", "napkin", "pad",
                  "light", "clock", "calendar", "salt", "spoon", "knife", "tissue", "glass", "bell", "net", "pan", "fitting",
                  "fitting", "screw", "hinge", "handle", "lock", "wheel", "castor", "caster", "leg", "part", "spare", "repair",
                  "pillow", "mattress", "blanket", "skirt", "frill", "decoration", "flower"}


def _grams(w):
    w = f"  {w} "
    return {w[i:i + 3] for i in range(len(w) - 2)}


def similar(a, b):
    """Same word spelt another way: analyser/analyzer, almirah/almira, luminaire/luminare."""
    if a == b:
        return 1.0
    if min(len(a), len(b)) < 5:
        return 0.0
    ga, gb = _grams(a), _grams(b)
    return len(ga & gb) / len(ga | gb)


# close in spelling, different things
NOT_SAME = {frozenset(p) for p in [("table", "tablet"), ("tables", "tablets"), ("table", "tablets"), ("tables", "tablet"),
                                   ("printer", "printed"), ("printer", "printing"), ("printers", "printed")]}


def same(a, b):
    return a == b or (similar(a, b) >= 0.6 and frozenset((a, b)) not in NOT_SAME)


# ---------------------------------------------------------------- matching

MATCH, PARTLY, NONE = "match", "partly", "none"


def _explain_words(text, tokens):
    """'vessel' -> 'vessel means utensil' when the word list joined them."""
    out = []
    raw = re.findall(r"[a-z][a-z0-9.-]*", str(text).lower())
    for r in raw:
        r2 = singular(r.strip("."))
        c = _CANON.get(r2)
        if c and c != r2 and c in tokens:
            out.append(f"{r2} = {c}")
    for phrase, one in PHRASES.items():
        # "MS Office" is not mild steel: say it only when the short form was read that way
        if len(phrase) <= 4 and one in tokens and re.search(r"(?<![\w.])" + re.escape(phrase) + r"(?!\w)", str(text).lower()):
            out.append(f"{phrase.upper().strip('.')} = {one.replace('-', ' ')}")
    return out


def score(product, item, service=None):
    """How far a tender item is the firm's product. Returns (0..1, reasons).
    service: the bid is for work on goods (AMC, hiring); None to judge from the item itself."""
    s, why = _score(product, item, service)
    return s, list(why)


@functools.lru_cache(maxsize=300000)
def sells_service(product):
    """"computer AMC", "repair of printers", "security guards", "housekeeping": the firm sells work, not goods."""
    ws = words(product)
    return bool(ws) and (is_service(product) or any(w in SERVICE or w in SERVICE_NOUNS for w in ws))


_REPAIR = {"repair", "repairs", "repairing", "overhauling", "overhaul", "maintenance", "amc", "cmc", "camc", "servicing",
           "operation"}
# staff for hire in general: fits a general manpower bid, not one for a named trade ("Chartered Accountant")
LABOUR = {"manpower", "staff", "staffing", "labour", "labor", "workforce", "personnel", "worker", "workers"}
TRADES = SERVICE_NOUNS | {"financial", "finance", "chartered", "medical", "nursing", "nurse", "doctor", "paramedical",
                          "engineer", "engineering", "driver", "teacher", "legal", "lawyer", "programmer", "developer",
                          "pharmacist", "technician", "security", "it", "horticulture",
                          "gardener", "gardening", "housekeeping", "cleaning", "sweeper", "electrician", "plumber"}


def _score_service(product, item, service):
    """A service firm against a bid: only a bid for a service, and for work on the same thing.
    "computer AMC" fits "Annual Maintenance Service - Desktops"; "security guards" fits "Security Manpower Service"."""
    service = is_service(item) if service is None else service
    if not service:
        return 0.0, ()
    pw, iw = words(product), set(words(item))
    obj = [w for w in pw if w not in _WORK and w not in GENERIC and w not in WEAK] or [w for w in pw if w not in _WORK]
    if not obj or not iw:
        return 0.0, ()
    if set(obj) <= LABOUR and iw & TRADES:
        return 0.0, ()
    found = lambda w, ws: any(same(w, x) or w in _UNDER.get(x, ()) for x in ws)
    hit = [w for w in obj if found(w, iw)]
    if not hit:
        return 0.0, ()
    # all of "security guard", or part of it in the bid's own kind of service ("Security Manpower Service - ...");
    # a word deep in the details ("UPS Microtek V Guard") is not the service asked
    segs = [x for x in re.split(r"\s*-\s+|\s+-\s*", item) if x.strip()]
    # GeM's catch-all headings say nothing of the work: read the heading after them
    while len(segs) > 1 and re.fullmatch(r"\s*(?:custom bid for services?|facility management services?|lump\s?sum based|"
                                         r"manpower based.*|outcome based)\s*", segs[0], re.I):
        segs = segs[1:]
    kind = set(words(segs[0])) if len(segs) > 1 else set()
    scope = set(words(" ".join(segs[:2]))) if len(segs) > 1 else iw
    # the firm's work must be in the bid's own heading, not only in its details ("Biomedical Waste ... - cleaning")
    if not any(found(w, scope) for w in hit):
        return 0.0, ()
    head_words = set(re.findall(r"[a-z]+", segs[0].lower()))
    firm_repairs = bool(set(pw) & _REPAIR)
    if not firm_repairs and head_words & _REPAIR:
        return 0.0, ()  # a cleaning or guarding firm does not take repair or O&M work
    if firm_repairs and not set(re.findall(r"[a-z]+", item.lower())) & (_REPAIR | {"hiring", "hire", "rental", "lease", "leasing", "upkeep"}):
        return 0.0, ()  # a repair firm does not take an insurance or supply bid
    # the thing itself must be there ("guard" in "security guard"): "Integrated Security and Surveillance" is not guarding
    if obj[-1] not in hit or (len(hit) < len(obj) and not found(obj[-1], kind)):
        return 0.0, ()
    if kind & LABOUR and not set(pw) & LABOUR and not any(found(w, kind) for w in obj) \
            and not any(w in TRADES for w in hit):  # "Manpower Hiring - Chartered Accountant" is a CA firm's work
        return 0.0, ()
    s = 0.85 if len(hit) == len(obj) else 0.6
    why = [f"both are about {' and '.join(dict.fromkeys(hit)).replace('-', ' ')}", "the bid is for a service, which is what the firm sells"]
    missed = [w for w in obj if w not in hit]
    if missed:
        why.append(f"but the bid does not say {' '.join(missed).replace('-', ' ')}")
    return s, tuple(why)


@functools.lru_cache(maxsize=300000)
def _score(product, item, service=None):
    if sells_service(product):
        return _score_service(product, item, service)
    pw, iw = words(product), words(item)
    ph, ih = head(product), head(item)
    if not pw or not iw or not ph:
        return 0.0, ()
    why = []
    if ih and same(ph, ih):
        h = 1.0
        why.append(f"both mean {ih.replace('-', ' ')}" if ph == ih else f"{ph} and {ih} are the same word spelt differently")
    elif ih and ph in _UNDER.get(ih, set()):
        h = 0.8
        why.append(f"{ph} covers {ih}")
    elif any(same(ph, w) for w in iw):
        # "Tool kit for food processing" mentions food but is a tool kit
        h = 0.6 if (ih and ih not in GENERIC and ih not in SERVICE) else 0.75
        why.append(f"the item mentions {ph.replace('-', ' ')}")
        if ((ih in _UNDER and not (_UNDER[ih] & (_UNDER.get(ph, set()) | {ph}))) or (ih and ih.endswith("-machine"))
                or ih in _FOR_IT or ih in _MADE_FOR or _describes(ph, item, ih)):
            # "Laptop ... Windows 11" is a laptop; "Straw Reaper" is a reaper
            h = 0.4
            why.append(f"but the item is a {ih.replace('-', ' ')}")
    elif ih and ih in _UNDER.get(ph, set()):
        h = 0.5
        why.append(f"the item asks for {ih} in general")
    else:
        return 0.0, ()
    service = is_service(item) if service is None else service
    if service and (ph in SERVICE or is_service(product) or any(w in SERVICE for w in re.findall(r"[a-z]+", product.lower()))):
        service = False  # the firm itself sells the work: "housekeeping services", "computer AMC"
    if service and ph not in SERVICE:
        why.append("but the bid is for work on it (maintenance, repair or hiring), not for the goods")
        h = min(h, 0.6)
    cap = 0.6 if service and ph not in SERVICE else 1.0
    mods = [w for w in pw if w != ph and w not in WEAK and w not in GENERIC and w not in EDITION]
    if not mods:
        return min(h, cap), tuple(why)
    got, credit = 0.0, 0.0
    item_mats = {w for w in iw if w in MATERIALS}
    # the item's own describing words, the ones the firm did not use: "DSLR video camera" against "CCTV camera"
    theirs = [w for w in dict.fromkeys(iw) if w != ih and w not in WEAK and not any(same(w, x) for x in pw)
              and w not in SERVICE]
    for m in mods:
        credit += 1
        if any(same(m, w) for w in iw):
            got += 1
        elif m in MATERIALS and item_mats:
            why.append(f"but the item is {', '.join(sorted(x.replace('-', ' ') for x in item_mats))}, not {m.replace('-', ' ')}")
        elif theirs:
            got += 0.2  # the item names a different kind
            why.append(f"but the item says {' '.join(theirs[:4]).replace('-', ' ')}, not {m.replace('-', ' ')}")
        else:
            got += 0.6  # the item does not say: it may take any
    return round(min(cap, 0.65 * h + 0.35 * got / credit), 3), tuple(why)


def _short(names, n=3):
    parts = names.split(", ")
    return ", ".join(parts[:n]) + (" and more" if len(parts) > n else "")


def _frame(name, parts):
    """A service named over several things keeps its work word on each:
    "repair of desktops and printers" -> "repair of desktops", "repair of printers";
    "cleaning and sanitation services" -> "cleaning services", "sanitation services"."""
    pre = re.match(r"^\s*((?:[\w-]+\s+){0,2}?[\w-]+\s+(?:of|for))\s+", name, re.I)
    pre = pre.group(1) if pre and any(w in _WORK or w in SERVICE for w in re.findall(r"[a-z]+", pre.group(1).lower())) else ""
    post = re.search(r"\s(services?|amc|cmc|camc|maintenance|repairs?|servicing|hiring|outsourcing)\s*$", name, re.I)
    post = post.group(1) if post else ""
    out = []
    for p in parts:
        if sells_service(p):
            out.append(p)
        elif pre:
            out.append(f"{pre} {p}")
        elif post:
            out.append(f"{p} {post}")
        else:
            out.append(p)
    return out


def fits(m):
    """Whether a tender belongs in a firm's own list: the bid asks for what the firm sells. A near kind of thing
    counts only in a bid of one or two items, and never goods for a service or a service for goods."""
    if m["status"] == MATCH:
        return True
    if any(w.startswith("but the item") for w in m["why"]) and (m["score"] < 0.5 or any(w.startswith("the item mentions") for w in m["why"])):
        return False  # only mentioned, and the bid itself names something else ("Positive Plates" is no steel plate)
    share = m["matched"] / m["items"] if m["items"] else 0
    # three or more of the firm's own items, a tenth of a long bid or more: worth its look
    if m.get("others", 0) >= 3 and m["matched"] < m["others"] / 3:
        return False  # "Desktops, UPS, printers, toner ... and a computer table": a bid for other things
    if m["score"] >= 0.75 and m["items"] <= 6 and any(w.startswith("it also asks for other things") for w in m["why"]):
        return True  # the firm's own goods in a short mixed list: one to check first, not to hide
    many = m.get("strong", 0) >= 3 and m["strong"] / max(m["items"], 1) >= 0.1
    near = m["items"] <= 2 or (m["score"] >= 0.7 and share >= 0.25) or (m["score"] >= 0.6 and share >= 0.4) or many
    return m["status"] == PARTLY and near and not any("work on it" in w or ("items in this bid" in w and not many) for w in m["why"])


def items_of(text):
    """A custom bid lists many items in one line, separated by ' , '."""
    t = re.sub(r"^custom bid for (?:services|goods)\s*-\s*", "", str(text or ""), flags=re.I)
    # a service bid's "; " parts are its details ("Desktop PC; Acer"), not more items
    parts = [p.strip() for p in re.split(r"\s+,\s+", t) if p.strip()]
    return parts or [t]


def match(products, item_text):
    """products: [{"name", "role"}] or names. Returns
    {"status": match|partly|none, "score", "product", "item", "why": [..], "items": n, "matched": n}.
    Remembered: every page asks the same firm against the same items again."""
    names = tuple(p["name"] if isinstance(p, dict) else str(p) for p in products or [])
    out = _match(names, str(item_text or ""))
    return {**out, "why": list(out["why"])}


@functools.lru_cache(maxsize=300000)
def _match(names, item_text):
    names = [n for n in names if n and n.strip()]
    split = []
    for n in names:
        parts = [x.strip() for x in re.split(r"\s+(?:and|&)\s+|\s*/\s*", n) if words(x)]
        if len(parts) > 1 and sells_service(n):
            parts = _frame(n, parts)
        split += [n] + (parts if len(parts) > 1 else [])
    names = list(dict.fromkeys(split))
    items = items_of(item_text)
    best = {"status": NONE, "score": 0.0, "product": None, "item": None, "why": [], "items": len(items), "matched": 0, "strong": 0, "others": 0}
    if not names or not item_text:
        return best
    hits, strong = set(), set()
    # "AMC of ... - CCTV cameras , DVRs": every part is the service; "Custom Bid for Services - ..." too, unless a purchase
    service = is_service(items[0]) or (bool(re.match(r"\s*custom bid for services?\b", item_text, re.I)) and is_service(item_text))
    for it in items:
        for n in names:
            s, why = score(n, it, service=service or is_service(it))
            if s >= 0.45:
                hits.add(it)
            if s >= 0.75:
                strong.add(it)
            if s > best["score"]:
                best.update(score=s, product=n, item=it, why=list(why) + _explain_words(f"{n} {it}", set(words(n)) & set(words(it))))
    best["matched"] = len(hits)
    best["strong"] = len(strong)
    best["status"] = MATCH if best["score"] >= 0.75 else PARTLY if best["score"] >= 0.45 else NONE
    why = list(dict.fromkeys(best["why"]))
    # a long bid of other things with one of the firm's in it is not a bid for what the firm sells
    share = len(hits) / len(items)
    if best["status"] != NONE and len(items) >= 4 and ((len(hits) <= 1 and share < 0.25) or share < 0.15):
        why.append(f"but only {len(hits)} of the {len(items)} items in this bid")
        best["status"] = PARTLY if best["status"] == MATCH else NONE
    # the other items GeM names plainly as other things (a printer, a CCTV camera); an item the rules cannot
    # read ("Cross Trsiner Machine Exmt") is left out of the count, not held against the bid
    others = [h for h in (head(it) for it in items if it not in hits) if h and h in _UNDER]
    best["others"] = len(others)
    if best["status"] == MATCH and len(items) >= 3 and len(others) >= 2 and len(hits) < len(others):
        # mostly other things: GeM often wants one price for the whole bid, so it is one to check first
        names = ", ".join(dict.fromkeys(o.replace("-", " ") for o in others[:12]))
        why.append(f"it also asks for other things ({_short(names)}): {len(hits)} of its {len(items)} items are yours")
        best["status"] = PARTLY
    elif best["status"] == MATCH and 2 <= len(items) <= 6 and len(hits) * 2 < len(items):
        # a short list is read item by item: if most of it is something else, the firm checks it first
        rest = [h for h in (head(it) for it in items if it not in hits) if h]
        names = ", ".join(dict.fromkeys(o.replace("-", " ") for o in rest[:12]))
        why.append(f"it also asks for other things ({_short(names)}): {len(hits)} of its {len(items)} items are yours")
        best["status"] = PARTLY
    best["why"] = tuple(why)
    return best


# ---------------------------------------------------------------- the firm's own words

MAKE = (r"make|makes|making|manufacture|manufactures|manufacturing|produce|produces|producing|fabricate|fabricates|"
        r"build|builds|assemble|assembles|"
        r"(?:we are (?:the |an? )?)?(?:oem|manufacturers?|makers?|producers?|fabricators?|assemblers?)"
        r"(?:\s*(?:&|and|cum)\s*(?:exporters?|suppliers?|traders?|dealers?))?\s+(?:of|for)|our (?:factory|unit|plant) (?:makes|produces)")
TRADE = (r"supply|supplies|supplying|sell|sells|selling|trade in|trades in|trading in|deal in|deals in|dealing in|"
         r"distribute|distributes|stock|stocks|resell|resells|stock and (?:sell|resell)|"
         r"(?:(?:we )?are )?(?:an? )?(?:authori[sz]ed )?(?:dealers?|distributors?|traders?|suppliers?|resellers?|stockists?|vendors?)"
         r"\s+(?:of|for|in)")
SERVICE_SAID = r"(?:we (?:do|provide|offer|undertake)|providers? of)"
_NUM = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|lakh|lac|lakhs|crore|cr|million)?"
_SCALE = {"k": 1e3, "thousand": 1e3, "lakh": 1e5, "lac": 1e5, "lakhs": 1e5, "crore": 1e7, "cr": 1e7, "million": 1e6}
_PER = {"day": 365, "daily": 365, "week": 52, "weekly": 52, "month": 12, "monthly": 12, "year": 1, "annum": 1,
        "annually": 1, "yearly": 1, "annual": 1}
_UNIT = r"units?|pieces?|pcs|nos?\.?|numbers?|sets?|items?|kg|kgs|litres?|liters?|tonnes?|tons?|mt|metres?|meters?|pairs?"
_NOTHING = re.compile(r"^(?:nothing|none|anything|everything|all|things|stuff|it|them|this|that)\b", re.I)


def _number(n, scale):
    v = float(n.replace(",", ""))
    return v * _SCALE.get((scale or "").lower(), 1)


def _cut_product_list(s):
    """'stainless steel vessels and pressure cookers for hospitals in Ludhiana' -> the two products.
    'HP and Dell laptops' -> 'HP laptops', 'Dell laptops'; 'medical equipment like ECG machines, monitors' -> all three."""
    s = re.sub(r"\([^)]*\)", " ", s)  # "(3 HP and 5 HP)"
    s = re.sub(r"^\s*(?:only|about|around|up to|upto|over)?\s*\d[\d,]*(?:\.\d+)?\s*(?:k|thousand|lakh)?\s*(?:%s)?\s*(?:of\s+)?" % _UNIT, "", s, flags=re.I)
    if re.match(r"\s*(?:a|an|per|each|every)\s+(?:day|week|month|year|annum)\b", s, re.I):
        return []
    s = re.split(r"\b(?:in|at|from|since|to|with a|having|and we|we|which|that|of about|about|around|upto|up to|"
                 r"capacity|turnover|every|per|each|daily|weekly|monthly|an? (?:day|week|month|year))\b|\d", s, maxsplit=1)[0]
    s = re.sub(r"\b(?:all kinds of|various|different|types of|range of|quality|high quality|good quality|"
               r"like|such as|including|namely|e\.g\.)\b", ",", s, flags=re.I)
    s = re.sub(r"\bfor\b.*$", "", s)  # "chairs for hospitals"
    parts = []
    for p in re.split(r",|/|;|\band\b|&|\bor\b|\+", s):
        p = re.sub(r"\s+", " ", p).strip(" .-:'\"")
        if p and len(p) > 1 and words(p) and not _NOTHING.match(p):
            parts.append(p)
    # a lone brand before "and": "HP and Dell laptops" -> the brand takes the next part's thing
    for i in range(len(parts) - 1):
        nxt = parts[i + 1].split()
        if len(parts[i].split()) == 1 and parts[i][:1].isupper() and len(nxt) >= 2 and nxt[0][:1].isupper():
            parts[i] = parts[i] + " " + " ".join(nxt[1:])
    # a lone capitalised word after a lower-case list is a place, not a product: "garden tools, Rajkot"
    if len(parts) > 1 and any(q.islower() for q in parts):
        parts = [q for q in parts if not (len(q.split()) == 1 and q[:1].isupper() and not q.isupper())]
    return parts


def describe(text, today=None):
    """Read a firm's own description. Returns
    {"products": [{"name", "role", "said"}], "capacity": {...} or None, "figures": {...}, "said": {field: words}}."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    today = today or date.today()
    products, said, figures = [], {}, {}
    seen = set()

    def add(names, role, words_):
        for n in names:
            k = n.lower()
            if k not in seen and not any(k in s_ for s_ in seen):
                seen.add(k)
                products.append({"name": n, "role": role, "said": words_})

    stop = r"(?=[.!?;]|$|\b(?:and|but) (?:also )?(?:we )?(?:%s|%s)\b)" % (MAKE, TRADE)
    for sent in re.split(r"(?<=[.!?;])\s+|\n+", t):
        sent = re.sub(r"^[^:]{2,60}:\s*(?=\w)", "", sent) if re.match(r"^[^:]{2,60}:\s*(?:%s|%s)" % (MAKE, TRADE), sent, re.I) else sent
        for m in re.finditer(r"\b(?:%s)\s+(?:of\s+)?(.+?)%s" % (MAKE, stop), sent, re.I):
            add(_cut_product_list(m.group(1)), "make", m.group(0))
        for m in re.finditer(r"\b(?:%s)\s+(?:of\s+)?(.+?)%s" % (TRADE, stop), sent, re.I):
            add(_cut_product_list(m.group(1)), "trade", m.group(0))
        # a service: "we do AMC of computers and printers", "security guard and housekeeping services"
        m = re.search(r"\b%s\s+(.+?)(?=[.!?;]|\bin\b|$)" % SERVICE_SAID, sent, re.I)
        if m and not re.search(r"\b(?:%s)\b" % MAKE, sent, re.I):
            whole = re.sub(r"\s+", " ", m.group(1)).strip(" ,.")
            # "security guards and housekeeping staff to offices" -> both services, without "to offices";
            # "AMC of computers and printers" keeps "AMC of" on each
            parts = _cut_product_list(whole)
            add(_frame(whole, parts) if len(parts) > 1 else parts or [whole], "trade", m.group(0))
        m = re.search(r"^\s*((?:[a-z]+\s+){0,4}?[a-z]+(?:\s+and\s+[a-z]+)?\s+services)\b", sent, re.I)
        if m and not re.match(r"\s*(?:we|our)\b", sent, re.I):  # "We offer ... services" was read just above
            add([m.group(1)], "trade", m.group(0))
        m = re.search(r"\b(?:products?|items?|we sell|range)\s*(?:are|is|include|:)\s*(.+?)(?=[.!?;]|$)", sent, re.I)
        if m:
            add(_cut_product_list(m.group(1)), "make" if re.search(MAKE, t, re.I) else "trade", m.group(0))
        # "we can deliver at most 200 hospital beds"
        m = re.search(r"\b(?:supply|deliver|make|produce)\s+(?:only|at most|up ?to|max(?:imum)?)\s+\d[\d,]*\s+(?!(?:%s)\b)([a-z][a-z ]{2,40})" % _UNIT, sent, re.I)
        if m:
            add(_cut_product_list(m.group(1)), "make" if re.search(r"make|produce", m.group(0), re.I) else "trade", m.group(0))

    capacity = None
    money = lambda at: re.search(r"(?:\b(?:turnover|rs|inr|revenue|sales|worth|value)\b|₹)\W*(?:\w+\W+){0,4}$", t[max(0, at - 60):at], re.I)
    rate = None
    for m in re.finditer(_NUM + r"\s*((?:[A-Za-z-]+\s+){0,3}?)(?:a|an|per|each|every|in a|in one|/)\s*(day|week|month|year|annum)\b"
                         r"|" + _NUM + r"\s*((?:[A-Za-z-]+\s+){0,3}?)(daily|weekly|monthly|yearly|annually)\b", t, re.I):
        if money(m.start()):
            continue
        if m.group(1):
            n, sc, between, per = m.group(1), m.group(2), m.group(3), m.group(4)
        else:
            n, sc, between, per = m.group(5), m.group(6), m.group(7), m.group(8)
        if sc and sc.lower() in ("lakh", "lac", "lakhs", "crore", "cr") and not between.strip():
            continue  # "50 lakh per annum" is money
        rate = (m, _number(n, sc), per.lower(), between)
        break
    if not rate:  # "annual capacity 5000 tonnes", "monthly production of 300 sets"
        m = re.search(r"\b(daily|weekly|monthly|annual|yearly)\s+(?:production\s+)?(?:capacity|production|output)\s*(?:of|is|:)?\s*(?:about|around)?\s*"
                      + _NUM + r"\s*((?:[A-Za-z-]+\s*){0,2})", t, re.I)
        if m:
            rate = (m, _number(m.group(2), m.group(3)), m.group(1).lower(), m.group(4))
    if rate:
        m, units, per, between = rate
        unit_word = re.search(_UNIT, between or "", re.I) or re.match(r"[A-Za-z-]+", (between or "").strip())
        capacity = {"units": units, "per": {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year",
                                            "annually": "year", "annum": "year", "annual": "year"}.get(per, per),
                    "per_year": units * _PER[per], "unit": unit_word.group(0).lower().rstrip(".") if unit_word else "units",
                    "said": m.group(0).strip()}
    else:
        m = re.search(r"\b(?:only|max(?:imum)?|at most|up ?to|not more than|capacity (?:of|is)?|can (?:make|supply|deliver|produce)(?: only| at most| up ?to)?)"
                      r"\s*(?:about|around)?\s*" + _NUM + r"\s*([A-Za-z-]+)?", t, re.I)
        if m and not money(m.start()) and not (m.group(2) or "").lower() in ("lakh", "lac", "lakhs", "crore", "cr"):
            word = (m.group(3) or "units").lower()
            if word in ("years", "year", "days", "day", "months", "month", "staff", "people", "employees", "workers", "kva", "hp", "kw"):
                m = None
            if m:
                capacity = {"units": _number(m.group(1), m.group(2)), "per": None, "per_year": None,
                            "unit": word if re.fullmatch(_UNIT, word) else "units", "said": m.group(0)}
    if capacity:
        said["capacity"] = capacity["said"]

    m = re.search(r"turnover\D{0,40}?(?:rs\.?|₹|inr)?\s*" + _NUM + r"\s*(lakh|lac|lakhs|crore|cr|l)?\b", t, re.I)
    if m:
        v = float(m.group(1).replace(",", ""))
        unit = (m.group(3) or m.group(2) or "").lower()
        lakh = v * 100 if unit in ("crore", "cr") else v if unit in ("lakh", "lac", "lakhs", "l") else v / 1e5 if v > 10000 else None
        if lakh is not None:
            figures["avg_turnover_lakh"] = round(lakh, 2)
            said["avg_turnover_lakh"] = m.group(0)
    m = re.search(r"(\d{1,2})\+?\s*(?:years?|yrs?)\s*(?:of\s*)?(?:experience|in business|old|in the business|in this line|supplying|of supply)", t, re.I) \
        or re.search(r"\b(?:since|established|estd\.?|est\.|started|founded|set up|incorporated|in business since)\s*(?:in\s*)?((?:19|20)\d\d)\b", t, re.I) \
        or re.search(r"(\d{1,2})\+?\s*(?:years?|yrs?)\s*(?=[.;,]|$)(?<!warranty)", t, re.I)
    if m and not re.search(r"warrant|guarant|old\b", t[m.end():m.end() + 12], re.I):
        v = int(m.group(1))
        if v <= today.year:
            figures["experience_years"] = float(today.year - v if v > 1900 else v)
            said["experience_years"] = m.group(0)
    m = re.search(r"(?:supplied|delivered|sold)\s*(?:about|around|over|up to)?\s*" + _NUM +
                  r"\s*(?:units?|pieces?|pcs|nos?|sets?)?\s*(?:to|for)\s*(?:the\s*)?(?:govt|government|psu|gem)[^.]*?(?:in (?:a|one) year|a year|per year|yearly)", t, re.I)
    if m:
        figures["max_similar_qty_one_year"] = _number(m.group(1), m.group(2))
        said["max_similar_qty_one_year"] = m.group(0)

    makes = any(p["role"] == "make" for p in products) or re.search(r"\b(?:oem|our own (?:factory|unit|plant)|manufactur)", t, re.I)
    trades = re.search(r"\b(?:dealer|distributor|trader|reseller|stockist|we do not make|we don't make)s?\b", t, re.I)
    if makes and not trades:
        figures["is_oem"] = True
        said["is_oem"] = "you make what you sell"
    elif products and not makes:
        figures["is_oem"] = False
        said["is_oem"] = "you trade, the products are made by others"
    no_mse = re.search(r"\b(?:not (?:an? )?(?:udyam|msme|mse)|no udyam|non[- ]?(?:msme|mse))\b", t, re.I)
    m = re.search(r"\b(?:udyam|msme|mse|micro (?:and|&) small|small (?:scale|enterprise)|micro enterprise)\b[^.]*", t, re.I)
    if no_mse:
        figures["is_mse"] = False
        said["is_mse"] = no_mse.group(0)
    elif m:
        figures["is_mse"] = True
        said["is_mse"] = m.group(0)[:80]
    m = re.search(r"\b(?:dpiit|recogni[sz]ed start-?up|startup india|start-?up)\b[^.]*", t, re.I)
    if m and not re.search(r"\bnot (?:an? )?(?:dpiit )?start-?up\b", t, re.I):
        figures["is_startup"] = True
        said["is_startup"] = m.group(0)[:80]
    m = re.search(r"\bBIS (?:licen[cs]e|certified|mark|registered|registration)|\bISI (?:mark|marked)\b", t, re.I)
    if m:
        figures["has_bis"] = True
        said["has_bis"] = m.group(0)
    # standing certificates the firm says it holds: "ISO 9001 certified", "ISO 9001:2015 and ISO 14001"
    isos = list(dict.fromkeys(re.findall(r"\bISO\s*[:-]?\s*(\d{4,5})\b", t, re.I)))
    if isos and not re.search(r"\b(?:no|not|without|applied for)\b[^.]{0,20}\bISO\b"
                              r"|\bISO\s*[:-]?\s*\d{4,5}[^.]{0,25}\b(?:applied|pending|in process|under process|awaited|expired)\b", t, re.I):
        figures["documents"] = [f"ISO {n} certificate" for n in isos]
        said["documents"] = ", ".join(f"ISO {n}" for n in isos)
    m = re.search(r"\b(?:based in|located in|from|factory in|unit in|office in|in)\s+([A-Z][a-z]+(?:\s[A-Z][a-z]+)?)\b", str(text or "")) \
        or re.search(r",\s*([A-Z][a-z]{3,})\s*[;.]", str(text or ""))
    if m and m.group(1) not in ("India", "Government", "GeM", "We", "Our", "Turnover", "Udyam"):
        figures["place"] = m.group(1)
        said["place"] = m.group(0)
    return {"products": products, "capacity": capacity, "figures": figures, "said": said}


PER_YEAR = {"day": 365, "week": 52, "month": 12, "year": 1}


def capacity_in(capacity, days):
    """How many units the firm can make in `days`, or None when its capacity has no time attached."""
    if not capacity:
        return None
    if capacity.get("per_year"):
        return capacity["per_year"] * days / 365 if days else None
    return capacity.get("units")


def sells_text(products):
    """The comma list the GeM sync searches for."""
    return ", ".join(p["name"] if isinstance(p, dict) else str(p) for p in products or [])


def from_profile(profile):
    """The firm's products. The 'what the firm sells' line is the list (the firm may edit it by hand);
    a product it confirmed from its own description lends its made-or-traded role."""
    confirmed = [p for p in profile.get("products") or [] if isinstance(p, dict) and p.get("name")]
    role = {p["name"].strip().lower(): p.get("role") for p in confirmed}
    default = "make" if profile.get("is_oem") else "trade"
    names = [s.strip() for s in re.split(r"[,;\n]+", profile.get("sells") or "") if s.strip()]
    # a firm that writes "stationary" means stationery (on a bid, "stationary" is a fixed machine: kept as it is)
    names = [re.sub(r"(?i)^stationary(?=\s*(?:items?|goods|products?|supplies|materials?|stores?)?\s*$)", "stationery", n)
             for n in names]
    if not names:
        return [{"name": p["name"], "role": p.get("role") or default} for p in confirmed]
    return [{"name": n, "role": role.get(n.lower()) or default} for n in names]
