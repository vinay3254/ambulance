import random
from backend.models import (
    Ambulance, AmbulanceType, AmbulanceStatus,
    Hospital, TrafficSignal, Waypoint
)


HOTSPOTS = [
    {"lat": 17.4435, "lng": 78.5031, "intensity": 0.9,  "label": "Secunderabad Rly Station"},
    {"lat": 17.3608, "lng": 78.4750, "intensity": 0.7,  "label": "Old City"},
    {"lat": 17.4300, "lng": 78.3800, "intensity": 0.8,  "label": "HITEC City / Madhapur"},
    {"lat": 17.3908, "lng": 78.4706, "intensity": 0.75, "label": "Nampally / Abids"},
    {"lat": 17.4374, "lng": 78.4487, "intensity": 0.6,  "label": "Ameerpet Junction"},
]


def get_initial_state() -> dict:
    random.seed(42)

    # ------------------------------------------------------------------
    # Ambulances
    # ------------------------------------------------------------------
    ambulance_defs = [
        ("A001", "BLS",      "108",     17.4400, 78.4700, "Secunderabad"),
        ("A002", "ALS",      "108",     17.3600, 78.5000, "LB Nagar"),
        ("A003", "BLS",      "108",     17.3950, 78.4600, "Banjara Hills"),
        ("A004", "Neonatal", "102",     17.4200, 78.4800, "Begumpet"),
        ("A005", "ALS",      "102",     17.3700, 78.4400, "Mehdipatnam"),
        ("A006", "BLS",      "108",     17.4100, 78.5100, "Trimulgherry"),
        ("A007", "ALS",      "private", 17.3850, 78.5200, "Dilsukhnagar"),
        ("A008", "BLS",      "108",     17.4300, 78.4200, "Jubilee Hills"),
        ("A009", "Neonatal", "102",     17.3750, 78.5500, "Uppal"),
        ("A010", "BLS",      "private", 17.4500, 78.3800, "Madhapur"),
        ("A011", "ALS",      "108",     17.3650, 78.4750, "Nampally"),
        ("A012", "BLS",      "108",     17.4050, 78.4950, "Musheerabad"),
        ("A013", "ALS",      "private", 17.3900, 78.4300, "Somajiguda"),
        ("A014", "BLS",      "108",     17.4450, 78.5200, "Alwal"),
        ("A015", "BLS",      "102",     17.3550, 78.5100, "Santoshnagar"),
    ]

    type_map = {
        "ALS":      AmbulanceType.ALS,
        "BLS":      AmbulanceType.BLS,
        "Neonatal": AmbulanceType.NEONATAL,
    }

    ambulances: dict[str, Ambulance] = {}
    for aid, atype, network, lat, lng, area in ambulance_defs:
        num = aid[1:]  # "001", "002", …
        ambulances[aid] = Ambulance(
            id=aid,
            name=f"AMB-{num} ({atype})",
            type=type_map[atype],
            network=network,
            status=AmbulanceStatus.AVAILABLE,
            lat=lat,
            lng=lng,
            fuel=round(85 + random.uniform(0, 15), 1),
            crew=random.choice([2, 3]),
        )

    # ------------------------------------------------------------------
    # Hospitals
    # ------------------------------------------------------------------
    hospitals: dict[str, Hospital] = {
        "H001": Hospital(
            id="H001",
            name="Apollo Hospital",
            address="Jubilee Hills, Hyderabad",
            lat=17.4239, lng=78.4738,
            icu_total=30,  icu_available=18,
            trauma_total=8, trauma_available=5,
            specialists=["cardiac", "neuro", "trauma"],
            blood_bank={"A+": 15, "O-": 8, "B+": 12, "AB+": 5, "A-": 3, "O+": 20},
            contact="040-23607777",
        ),
        "H002": Hospital(
            id="H002",
            name="KIMS Hospital",
            address="Kondapur, Hyderabad",
            lat=17.4252, lng=78.4082,
            icu_total=25,  icu_available=12,
            trauma_total=6, trauma_available=3,
            specialists=["cardiac", "maternity", "trauma"],
            blood_bank={"A+": 10, "O-": 5, "B+": 8, "AB+": 3, "A-": 2, "O+": 15},
            contact="040-44885000",
        ),
        "H003": Hospital(
            id="H003",
            name="Yashoda Hospital",
            address="Secunderabad, Hyderabad",
            lat=17.4435, lng=78.5031,
            icu_total=40,  icu_available=22,
            trauma_total=10, trauma_available=7,
            specialists=["cardiac", "neuro", "trauma", "maternity"],
            blood_bank={"A+": 20, "O-": 12, "B+": 15, "AB+": 8, "A-": 5, "O+": 25},
            contact="040-67191919",
        ),
        "H004": Hospital(
            id="H004",
            name="Gandhi Hospital",
            address="Musheerabad, Hyderabad",
            lat=17.3862, lng=78.4741,
            icu_total=60,  icu_available=28,
            trauma_total=15, trauma_available=10,
            specialists=["trauma", "maternity"],
            blood_bank={"A+": 30, "O-": 15, "B+": 20, "AB+": 10, "A-": 8, "O+": 40},
            contact="040-20204040",
        ),
        "H005": Hospital(
            id="H005",
            name="Osmania Hospital",
            address="Afzalgunj, Hyderabad",
            lat=17.3726, lng=78.4754,
            icu_total=50,  icu_available=15,
            trauma_total=12, trauma_available=6,
            specialists=["trauma", "general"],
            blood_bank={"A+": 25, "O-": 10, "B+": 18, "AB+": 7, "A-": 6, "O+": 30},
            contact="040-24600124",
        ),
        "H006": Hospital(
            id="H006",
            name="Care Hospital",
            address="Banjara Hills, Hyderabad",
            lat=17.4468, lng=78.3996,
            icu_total=20,  icu_available=14,
            trauma_total=5, trauma_available=4,
            specialists=["cardiac", "neuro"],
            blood_bank={"A+": 8, "O-": 4, "B+": 6, "AB+": 2, "A-": 1, "O+": 10},
            contact="040-30410000",
        ),
        "H007": Hospital(
            id="H007",
            name="Rainbow Hospital",
            address="Banjara Hills, Hyderabad",
            lat=17.4010, lng=78.4680,
            icu_total=15,  icu_available=10,
            trauma_total=4, trauma_available=3,
            specialists=["neonatal", "maternity"],
            blood_bank={"A+": 6, "O-": 3, "B+": 5, "AB+": 2, "A-": 1, "O+": 8},
            contact="040-44558585",
        ),
        "H008": Hospital(
            id="H008",
            name="NIMS",
            address="Punjagutta, Hyderabad",
            lat=17.3942, lng=78.4601,
            icu_total=35,  icu_available=20,
            trauma_total=8, trauma_available=5,
            specialists=["neuro", "trauma"],
            blood_bank={"A+": 15, "O-": 8, "B+": 12, "AB+": 5, "A-": 3, "O+": 18},
            contact="040-23489000",
        ),
    }

    # ------------------------------------------------------------------
    # Traffic Signals
    # ------------------------------------------------------------------
    signal_defs = [
        ("S001", 17.4281, 78.4500, "Panjagutta Circle"),
        ("S002", 17.4406, 78.4573, "Begumpet X-roads"),
        ("S003", 17.4138, 78.4461, "Banjara Hills R5"),
        ("S004", 17.4215, 78.4134, "Jubilee Hills Checkpost"),
        ("S005", 17.4374, 78.4487, "Ameerpet"),
        ("S006", 17.4436, 78.4297, "SR Nagar"),
        ("S007", 17.4220, 78.4321, "Rethi Bowli"),
        ("S008", 17.4343, 78.4584, "Greenlands"),
        ("S009", 17.3906, 78.4904, "Narayanguda"),
        ("S010", 17.3828, 78.4839, "Koti"),
        ("S011", 17.3836, 78.4754, "Abids"),
        ("S012", 17.3908, 78.4706, "Nampally"),
        ("S013", 17.3953, 78.4389, "Mehdipatnam"),
        ("S014", 17.4084, 78.4171, "Tolichowki"),
        ("S015", 17.4625, 78.3601, "Kondapur"),
        ("S016", 17.4401, 78.3489, "Gachibowli"),
        ("S017", 17.4956, 78.3610, "Miyapur"),
        ("S018", 17.3451, 78.5496, "LB Nagar"),
        ("S019", 17.3687, 78.5263, "Dilsukhnagar"),
        ("S020", 17.4397, 78.4997, "Secunderabad"),
    ]

    signals: dict[str, TrafficSignal] = {}
    for sid, lat, lng, label in signal_defs:
        signals[sid] = TrafficSignal(id=sid, lat=lat, lng=lng)

    return {
        "ambulances": ambulances,
        "hospitals":  hospitals,
        "signals":    signals,
    }
