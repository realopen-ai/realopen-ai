"""French and Arabic texts of the spreadsheet templates.

The templates write English labels. These tables hold their translations for the
templates in TRANSLATED_PATTERNS, which are applied by excel_translate.py.
"""

from __future__ import annotations

from typing import Dict, Tuple

Pair = Tuple[str, str]  # French, Arabic

TRANSLATED_PATTERNS = frozenset(
    {
        "amortization",
        "break_even",
        "budget",
        "cashflow_forecast",
        "expense_report",
        "invoice",
        "net_worth",
        "price_list",
        "savings_goal",
        "subscription_tracker",
        "timesheet",
        "receivables",
        "project_plan",
        "sales_tracker",
        "payroll",
        "crm_pipeline",
        "kpi_report",
        "leave_tracker",
        "expense_split",
        "event_planner",
        "shift_schedule",
        "inventory",
        "habit_tracker",
        "meal_planner",
    }
)

# Words that route a request to a template. The English ones are in each pattern.
KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "habit_tracker": (
        "habitude",
        "habitudes",
        "عادة",
        "عادات",
        "عاداتي",
        "العادات",
        "روتين",
    ),
    "meal_planner": (
        "repas",
        "liste de courses",
        "idées de dîner",
        "وجبة",
        "وجبات",
        "الوجبات",
        "قائمة التسوق",
        "قائمة طعام",
    ),
    "receivables": (
        "créance",
        "impayé",
        "impayée",
        "factures en retard",
        "مستحقات",
        "فواتير غير مدفوعة",
        "الفواتير غير المدفوعة",
    ),
    "project_plan": (
        "projet",
        "jalon",
        "tâche",
        "planning",
        "échéancier",
        "مشروع",
        "مشروعي",
        "مهام",
    ),
    "inventory": (
        "inventaire",
        "liste de mes biens",
        "numéro de série",
        "garanties",
        "جرد",
        "المخزون",
        "مخزون",
        "الضمان",
    ),
    "event_planner": (
        "mariage",
        "événement",
        "liste d'invités",
        "liste des invités",
        "invités",
        "حفل زفاف",
        "زفاف",
        "مناسبة",
        "قائمة المدعوين",
        "المدعوين",
    ),
    "shift_schedule": (
        "planning des équipes",
        "planning du personnel",
        "horaires de travail",
        "roulement",
        "جدول المناوبات",
        "المناوبات",
        "جدول الورديات",
        "الورديات",
    ),
    "leave_tracker": (
        "congés",
        "congé",
        "absences",
        "solde de congés",
        "إجازات",
        "الإجازات",
        "إجازات الموظفين",
    ),
    "expense_split": (
        "dépenses partagées",
        "dépenses communes",
        "partager les dépenses",
        "partage des dépenses",
        "colocation",
        "colocataire",
        "تقسيم المصاريف",
        "المصاريف المشتركة",
        "مصاريف مشتركة",
    ),
    "kpi_report": ("indicateurs clés", "tableau de bord kpi", "مؤشرات الأداء"),
    "crm_pipeline": ("pipeline commercial", "affaires en cours", "مسار المبيعات", "مسار الصفقات"),
    "sales_tracker": ("vente", "vendu", "chiffre d'affaires", "مبيعات", "مبيعاتي"),
    "payroll": (
        "fiche de paie",
        "bulletin de paie",
        "bulletin de salaire",
        "registre de paie",
        "salaires des employés",
        "رواتب",
        "كشف الرواتب",
        "رواتب الموظفين",
    ),
    "subscription_tracker": ("abonnement", "اشتراك", "اشتراكات", "اشتراكاتي"),
    "timesheet": (
        "feuille de temps",
        "feuille d'heures",
        "relevé d'heures",
        "heures travaillées",
        "heures de travail",
        "ساعات العمل",
        "ساعات عمل",
        "ساعات عملي",
    ),
    "amortization": (
        "prêt",
        "emprunt",
        "crédit",
        "mensualité",
        "amortissement",
        "hypothécaire",
        "قرض",
        "القرض",
        "أقساط",
    ),
    "break_even": (
        "seuil de rentabilité",
        "point mort",
        "coûts fixes",
        "coûts variables",
        "charges fixes",
        "نقطة التعادل",
    ),
    "budget": (
        "dépense",
        "revenus",
        "épargne",
        "ميزانية",
        "الميزانية",
        "مصاريف",
        "المصاريف",
    ),
    "cashflow_forecast": ("trésorerie", "تدفق نقدي", "التدفق النقدي", "التدفقات النقدية"),
    "expense_report": (
        "note de frais",
        "notes de frais",
        "frais",
        "remboursement",
        "مصاريف",
        "المصاريف",
        "تقرير المصاريف",
    ),
    "invoice": ("facture", "فاتورة", "الفاتورة"),
    "net_worth": ("patrimoine", "valeur nette", "صافي الثروة", "ثروتي"),
    "price_list": (
        "liste de prix",
        "liste des prix",
        "grille tarifaire",
        "tarifs",
        "قائمة أسعار",
        "قائمة الأسعار",
    ),
    "savings_goal": (
        "objectif d'épargne",
        "objectif d’épargne",
        "épargner",
        "économiser",
        "mettre de côté",
        "ادخار",
        "الادخار",
        "توفير",
    ),
}

SHEETS: Dict[str, Pair] = {
    "Tracker": ("Suivi", "المتابعة"),
    "Habits": ("Habitudes", "العادات"),
    "Shopping List": ("Liste de courses", "قائمة التسوق"),
    "Analysis": ("Analyse", "التحليل"),
    "Pipeline": ("Affaires", "الصفقات"),
    "Stages": ("Étapes", "المراحل"),
    "Inventory": ("Inventaire", "المخزون"),
    "Dashboard": ("Tableau de bord", "لوحة المتابعة"),
    "Locations": ("Emplacements", "الأماكن"),
    "Instructions": ("Mode d’emploi", "التعليمات"),
    "Event": ("Événement", "المناسبة"),
    "Guests": ("Invités", "المدعوون"),
    "Vendors": ("Prestataires", "مقدمو الخدمات"),
    "Tasks": ("Tâches", "المهام"),
    "Rota": ("Planning", "الجدول"),
    "Codes": ("Codes", "الرموز"),
    "Balances": ("Soldes", "الأرصدة"),
    "Leave Log": ("Congés", "الإجازات"),
    "Calc": ("Calculs", "الحسابات"),
    "Scorecard": ("Indicateurs", "المؤشرات"),
    "Payroll": ("Paie", "الرواتب"),
    "Plan": ("Plan", "الخطة"),
    "Receivables": ("Créances", "المستحقات"),
    "Sales": ("Ventes", "المبيعات"),
    "Subscriptions": ("Abonnements", "الاشتراكات"),
    "Timesheet": ("Heures", "ساعات العمل"),
    "Amortization": ("Amortissement", "السداد"),
    "BreakEven": ("Rentabilité", "نقطة التعادل"),
    "Breakdown": ("Répartition", "التوزيع"),
    "Budget": ("Budget", "الميزانية"),
    "Categories": ("Catégories", "الفئات"),
    "Expenses": ("Dépenses", "المصاريف"),
    "Forecast": ("Prévisions", "التوقعات"),
    "Invoice": ("Facture", "فاتورة"),
    "NetWorth": ("Patrimoine", "صافي الثروة"),
    "Pricing": ("Tarifs", "الأسعار"),
    "Savings": ("Épargne", "الادخار"),
    "Summary": ("Résumé", "الملخص"),
}

# Values the formulas compare cells with. They change in both places, and even
# when they come from the request.
# Categories that a model tends to name in English, whatever the request.
CATEGORIES: Dict[str, Pair] = {
    "produce": ("fruits et légumes", "خضر وفواكه"),
    "vegetables": ("légumes", "خضروات"),
    "fruits": ("fruits", "فواكه"),
    "fruit": ("fruits", "فواكه"),
    "dairy": ("produits laitiers", "ألبان"),
    "meat": ("viande", "لحوم"),
    "fish": ("poisson", "أسماك"),
    "seafood": ("poisson", "أسماك"),
    "protein": ("protéines", "بروتينات"),
    "proteins": ("protéines", "بروتينات"),
    "grains": ("céréales", "حبوب"),
    "bakery": ("boulangerie", "مخبوزات"),
    "pantry": ("épicerie", "مواد أساسية"),
    "spices": ("épices", "توابل"),
    "drinks": ("boissons", "مشروبات"),
    "beverages": ("boissons", "مشروبات"),
    "frozen": ("surgelés", "مجمدات"),
    "snacks": ("en-cas", "وجبات خفيفة"),
    "accommodation": ("hébergement", "إقامة"),
    "lodging": ("hébergement", "إقامة"),
    "hotel": ("hôtel", "فندق"),
    "meal": ("repas", "وجبات"),
    "meals": ("repas", "وجبات"),
    "food": ("repas", "طعام"),
    "transport": ("transport", "نقل"),
    "transportation": ("transport", "نقل"),
    "travel": ("déplacement", "سفر"),
    "fuel": ("carburant", "وقود"),
    "parking": ("parking", "موقف السيارات"),
    "office supplies": ("fournitures de bureau", "لوازم مكتبية"),
    "entertainment": ("loisirs", "ترفيه"),
    "other": ("autre", "أخرى"),
    "electronics": ("électronique", "إلكترونيات"),
    "clothing": ("vêtements", "ملابس"),
    "kitchen": ("cuisine", "مطبخ"),
    "furniture": ("meubles", "أثاث"),
    "tools": ("outils", "أدوات"),
    "books": ("livres", "كتب"),
    "sports": ("sport", "رياضة"),
    "home office": ("bureau", "مكتب المنزل"),
    "living room": ("salon", "غرفة المعيشة"),
    "bedroom": ("chambre", "غرفة النوم"),
    "bathroom": ("salle de bain", "الحمام"),
    "garage": ("garage", "المرآب"),
    "storage unit": ("débarras", "المخزن"),
}

# French and Arabic words (without accents) for the values that templates expect,
# by the parameter they are used in. Unknown words would silently become a default.
_YES = ("oui", "vrai", "نعم")
_NO = ("non", "faux", "لا")
CHOICE_WORDS: Dict[Tuple[str, ...], Dict[str, Tuple[str, ...]]] = {
    ("target",): {
        "Daily": ("quotidien", "quotidienne", "tous les jours", "chaque jour", "يومي", "يوميا"),
        "Weekdays": ("en semaine", "jours ouvres", "ايام العمل"),
        "Custom": ("personnalise", "personnalisee", "autre", "مخصص"),
    },
    ("cycle", "billing_cycle", "frequency", "interval", "period"): {
        "monthly": ("mensuel", "mensuelle", "par mois", "mois", "شهري", "شهريا", "شهر"),
        "yearly": ("annuel", "annuelle", "par an", "an", "سنوي", "سنويا", "سنة"),
        "quarterly": ("trimestriel", "trimestrielle", "par trimestre", "ربع سنوي", "فصلي"),
        "weekly": (
            "hebdo",
            "hebdomadaire",
            "par semaine",
            "semaine",
            "اسبوعي",
            "اسبوعيا",
            "اسبوع",
        ),
    },
    ("pay_basis", "basis", "pay_type"): {
        "hourly": ("horaire", "a l'heure", "par heure", "heure", "بالساعة", "ساعة"),
        "monthly": ("mensuel", "mensuelle", "par mois", "mois", "salaire", "شهري", "شهر"),
    },
    ("active", "is_active", "status", "state"): {
        "active": ("actif", "active", "en cours", "نشط", "نشطة"),
        "cancelled": (
            "resilie",
            "resiliee",
            "annule",
            "annulee",
            "inactif",
            "ملغى",
            "ملغي",
            "ملغاة",
        ),
        "in stock": ("en stock", "disponible", "متوفر", "متاح"),
        "lent out": ("prete", "pretee", "معار", "معارة"),
        "sold": ("vendu", "vendue", "مباع", "مباعة"),
        "lost": ("perdu", "perdue", "مفقود", "مفقودة"),
        "retired": ("retire", "retiree", "donne", "jete", "hors service", "مستبعد", "مستبعدة"),
        "confirmed": ("confirme", "confirmee", "مؤكد", "مؤكدة"),
        "taken": ("pris", "prise", "deja pris", "مستهلكة", "منتهية"),
        "planned": ("prevu", "prevue", "planifie", "planifiee", "مخططة", "مخطط"),
        "not started": ("a faire", "pas commence", "non commence", "لم يبدا"),
        "completed": ("termine", "terminee", "fini", "finie", "fait", "مكتمل", "مكتملة", "منجز"),
        "blocked": ("bloque", "bloquee", "متوقف"),
        "on hold": ("en pause", "en attente", "معلق"),
    },
    ("condition",): {
        "New": ("neuf", "neuve", "nouveau", "جديد", "جديدة"),
        "Good": ("bon", "bonne", "bon etat", "جيد", "جيدة"),
        "Excellent": ("excellent etat", "tres bon", "tres bon etat", "ممتاز", "ممتازة"),
        "Fair": ("correct", "moyen", "etat moyen", "مقبول", "مقبولة"),
        "Poor": ("mauvais", "mauvais etat", "abime", "سيئ", "سيئة"),
    },
    ("rsvp", "response"): {
        "yes": (*_YES, "confirme", "confirmee", "present", "presente", "سيحضر", "مؤكد"),
        "no": (*_NO, "decline", "refuse", "absent", "absente", "لن يحضر", "اعتذر"),
    },
    ("type", "leave_type"): {
        "Vacation": ("vacances", "conge paye", "conges payes", "conge annuel", "اجازة سنوية"),
        "Sick": ("maladie", "arret maladie", "conge maladie", "اجازة مرضية"),
        "Unpaid": ("sans solde", "conge sans solde", "بدون راتب", "اجازة بدون راتب"),
    },
    ("stage", "phase", "stages", "stage_list"): {
        "Lead": ("piste", "عميل محتمل"),
        "Qualified": ("qualifie", "qualifiee", "مؤهل", "مؤهلة"),
        "Proposal": ("proposition", "devis envoye", "عرض", "عرض سعر"),
        "Negotiation": ("negociation", "en negociation", "تفاوض", "قيد التفاوض"),
        "Won": ("gagne", "gagnee", "conclu", "conclue", "رابحة", "مكسوبة"),
        "Lost": ("perdu", "perdue", "خاسرة", "مفقودة"),
    },
    ("direction",): {
        "in": ("entree", "encaissement", "recette", "دخول", "دخل", "وارد"),
        "out": ("sortie", "decaissement", "depense", "خروج", "مصروف", "صادر"),
    },
    ("paid_by",): {
        "Company": ("entreprise", "societe", "l'entreprise", "الشركة", "شركة"),
        "Personal": ("personnel", "personnelle", "employe", "شخصي"),
    },
    ("discount_type",): {
        "percent": ("pourcentage", "pourcent", "pour cent", "نسبة", "نسبة مئوية"),
        "amount": ("montant", "مبلغ"),
    },
    (
        "active",
        "is_active",
        "cancelled",
        "billable",
        "receipt",
        "milestone",
        "done",
        "completed",
        "is_done",
    ): {
        "yes": _YES,
        "no": _NO,
    },
}

CHOICES: Dict[str, Pair] = {
    "Current": ("Non échu", "غير مستحق"),
    "Overdue": ("En retard", "متأخر"),
    "Partial": ("Partiel", "جزئي"),
    "Paid": ("Payé", "مدفوع"),
    "Not Started": ("À faire", "لم يبدأ"),
    "In Progress": ("En cours", "قيد التنفيذ"),
    "Completed": ("Terminé", "مكتمل"),
    "Blocked": ("Bloqué", "متوقف"),
    "On Hold": ("En pause", "معلّق"),
    "Hourly": ("Horaire", "بالساعة"),
    "Monthly": ("Mensuel", "شهري"),
    "Active": ("Actif", "نشط"),
    "Cancelled": ("Résilié", "ملغى"),
    "weekly": ("hebdo", "أسبوعي"),
    "monthly": ("mensuel", "شهري"),
    "quarterly": ("trimestriel", "ربع سنوي"),
    "yearly": ("annuel", "سنوي"),
    "Personal": ("Personnel", "شخصي"),
    "Company": ("Entreprise", "الشركة"),
    "Yes": ("Oui", "نعم"),
    "No": ("Non", "لا"),
    "in": ("entrée", "دخول"),
    "out": ("sortie", "خروج"),
}

# Choices whose words mean something else in the other templates.
PATTERN_CHOICES: Dict[str, Dict[str, Pair]] = {
    "habit_tracker": {
        "Daily": ("Chaque jour", "كل يوم"),
        "Weekdays": ("En semaine", "أيام العمل"),
        "Custom": ("Autre", "مخصص"),
    },
    "meal_planner": {
        "Breakfast": ("Petit-déjeuner", "الفطور"),
        "Lunch": ("Déjeuner", "الغداء"),
        "Dinner": ("Dîner", "العشاء"),
        "Snack": ("Collation", "وجبة خفيفة"),
        "Monday": ("Lundi", "الإثنين"),
        "Tuesday": ("Mardi", "الثلاثاء"),
        "Wednesday": ("Mercredi", "الأربعاء"),
        "Thursday": ("Jeudi", "الخميس"),
        "Friday": ("Vendredi", "الجمعة"),
        "Saturday": ("Samedi", "السبت"),
        "Sunday": ("Dimanche", "الأحد"),
        "pcs": ("pièces", "قطعة"),
        "pack": ("paquet", "علبة"),
        "Other": ("Autre", "أخرى"),
    },
    "inventory": {
        "Item": ("Article", "الغرض"),
        "In Stock": ("En stock", "متوفر"),
        "Lent Out": ("Prêté", "معار"),
        "Sold": ("Vendu", "مباع"),
        "Lost": ("Perdu", "مفقود"),
        "Retired": ("Retiré", "مستبعد"),
        "New": ("Neuf", "جديد"),
        "Excellent": ("Excellent", "ممتاز"),
        "Good": ("Bon", "جيد"),
        "Fair": ("Correct", "مقبول"),
        "Poor": ("Mauvais", "سيئ"),
    },
    "event_planner": {
        "Pending": ("En attente", "قيد الانتظار"),
        "Confirmed": ("Confirmé", "مؤكد"),
        "Cancelled": ("Annulé", "ملغى"),
    },
    "shift_schedule": {
        "Morning": ("Matin", "صباح"),
        "Evening": ("Soir", "مساء"),
        "Night": ("Nuit", "ليل"),
        "Off": ("Repos", "راحة"),
    },
    "leave_tracker": {
        "Taken": ("Pris", "مستهلكة"),
        "Planned": ("Prévu", "مخططة"),
        "Cancelled": ("Annulé", "ملغاة"),
        "Vacation": ("Congés payés", "إجازة سنوية"),
        "Sick": ("Maladie", "إجازة مرضية"),
        "Unpaid": ("Sans solde", "بدون راتب"),
    },
    "expense_split": {
        "Is owed": ("À recevoir", "له"),
        "Owes": ("Doit", "عليه"),
        "Settled": ("Réglé", "مسدد"),
        "equal": ("égal", "متساوٍ"),
        "no members": ("aucun membre", "لا يوجد أعضاء"),
    },
    "kpi_report": {
        "On Track": ("Atteint", "محقق"),
        "Watch": ("À surveiller", "تحت المراقبة"),
        "Miss": ("Non atteint", "غير محقق"),
        "Higher": ("Plus haut", "الأعلى"),
        "Lower": ("Plus bas", "الأدنى"),
    },
    "crm_pipeline": {
        "Lead": ("Piste", "عميل محتمل"),
        "Qualified": ("Qualifié", "مؤهل"),
        "Proposal": ("Proposition", "عرض"),
        "Negotiation": ("Négociation", "تفاوض"),
        "Won": ("Gagné", "رابحة"),
        "Lost": ("Perdu", "خاسرة"),
        "Unassigned": ("Sans étape", "بدون مرحلة"),
    },
}

# Text produced by a formula.
FORMULA_TEXTS: Dict[str, Pair] = {
    "Mon": ("Lun", "الإثنين"),
    "Tue": ("Mar", "الثلاثاء"),
    "Wed": ("Mer", "الأربعاء"),
    "Thu": ("Jeu", "الخميس"),
    "Fri": ("Ven", "الجمعة"),
    "Sat": ("Sam", "السبت"),
    "Sun": ("Dim", "الأحد"),
    "<>Completed": ("<>Terminé", "<>مكتمل"),
    " active / ": (" actif(s) / ", " نشطة / "),
    " cancelled": (" résilié(s)", " ملغاة"),
    "no renewal dates": ("aucune date", "لا توجد تواريخ"),
    "Not reached": ("Non atteint", "لم يتحقق"),
    " of ": (" sur ", " من "),
    " months": (" mois", " أشهر"),
}

LABELS: Dict[str, Pair] = {
    # Habit tracker
    "Habit mark": ("Marque", "العلامة"),
    "✓ = done · x = missed · blank = pending": ("✓ = fait · x = manqué · vide = à venir", "✓ = تم · x = لم يتم · فارغ = قيد الانتظار"),
    "Invalid mark": ("Marque inconnue", "علامة غير صحيحة"),
    "Pick ✓ (done) or x (missed), or clear the cell.": ("Choisissez ✓ (fait) ou x (manqué), ou videz la cellule.", "اختر ✓ (تم) أو x (لم يتم) أو أفرغ الخلية."),
    "Day": ("Jour", "اليوم"),
    "Daily Score": ("Score du jour", "نتيجة اليوم"),
    "Daily %": ("% du jour", "% اليوم"),
    "Mark each habit ✓ (done) or x (missed) in its column — scores, streaks and the Dashboard update automatically. See the Instructions tab.": ("Marquez chaque habitude ✓ (fait) ou x (manqué) : tout le reste se calcule seul. Voir la feuille Mode d’emploi.", "ضع ✓ (تم) أو x (لم يتم) لكل عادة، ويُحسب الباقي تلقائيًا. راجع ورقة التعليمات."),
    "Habit": ("Habitude", "العادة"),
    "Current Streak": ("Série en cours", "السلسلة الحالية"),
    "Best Streak": ("Meilleure série", "أفضل سلسلة"),
    "Completion Rate": ("Taux de réussite", "نسبة الإنجاز"),
    "Completion Rate %": ("Taux de réussite", "نسبة الإنجاز"),
    "Daily Completion %": ("Réussite du jour (%)", "إنجاز اليوم (%)"),
    "Habit Dashboard": ("Tableau de bord des habitudes", "لوحة متابعة العادات"),
    "THIS MONTH": ("CE MOIS-CI", "هذا الشهر"),
    "Overall Completion Rate": ("Taux de réussite global", "نسبة الإنجاز الإجمالية"),
    "Habits Completed": ("Habitudes réalisées", "العادات المنجزة"),
    "Perfect Days": ("Journées parfaites", "أيام كاملة"),
    "Active Habits": ("Habitudes actives", "العادات النشطة"),
    "Total Completions (both months)": ("Total réalisé (deux mois)", "إجمالي الإنجازات (شهران)"),
    "Best Performing Habit": ("Habitude la mieux tenue", "أفضل عادة التزامًا"),
    "Needs Most Attention": ("Habitude à renforcer", "عادة تحتاج إلى اهتمام"),
    "HABIT STREAKS": ("SÉRIES PAR HABITUDE", "سلاسل العادات"),
    "When the habit is meant to happen.": ("Les jours prévus pour cette habitude.", "الأيام المخصصة لهذه العادة."),
    "Yes = counted in the Tracker's daily scores.": ("Oui = comptée dans le score du jour.", "نعم = تُحسب في نتيجة اليوم."),
    "Habit Name": ("Habitude", "العادة"),
    "Total Completions": ("Total réalisé", "إجمالي الإنجازات"),
    "Color": ("Couleur", "اللون"),
    "Edit only Name, Target, Active, Start Date and Color — the streak and completion columns update automatically.": ("Modifiez seulement le nom, l’objectif, l’activité, la date de début et la couleur : le reste se calcule seul.", "عدّل الاسم والهدف والنشاط وتاريخ البداية واللون فقط، ويُحسب الباقي تلقائيًا."),
    "This tab is documentation — every cell is locked. The Tracker, Dashboard, Habits and (hidden) Calc tabs do the actual work.": ("Cette feuille est un mode d’emploi ; ses cellules sont verrouillées.", "هذه الورقة دليل استخدام وخلاياها مقفلة."),
    "How to Use Your Habit Tracker": ("Utiliser votre suivi d’habitudes", "كيفية استخدام متابعة العادات"),
    "1. DAILY TRACKING — the Tracker tab": ("1. LE SUIVI DU JOUR (feuille Suivi)", "1. المتابعة اليومية (ورقة المتابعة)"),
    "Find today's row: it is highlighted in gold.": ("Trouvez la ligne du jour : elle est surlignée en jaune.", "ابحث عن صف اليوم: يظهر بالأصفر."),
    "For each habit you completed, pick ✓ from the dropdown (or type ✓).": ("Pour chaque habitude tenue, choisissez ✓ dans la liste.", "اختر ✓ من القائمة لكل عادة أنجزتها."),
    "Missed one? Mark it x. Leave a day blank while it is still pending.": ("Une habitude manquée ? Mettez x. Laissez vide ce qui reste à faire.", "فاتتك عادة؟ ضع x. اترك الخلية فارغة لما لم يحن وقته."),
    "Daily Score and Daily % fill in automatically — never type into them.": ("Le score et le pourcentage du jour se calculent seuls : n’y écrivez rien.", "تُحسب نتيجة اليوم ونسبته تلقائيًا: لا تكتب فيهما."),
    "Use the Notes column for anything worth remembering about the day.": ("Notez dans la colonne Notes ce que vous voulez retenir de la journée.", "اكتب في عمود الملاحظات ما تريد تذكره عن يومك."),
    "2. SET UP YOUR HABITS — the Habits tab": ("2. VOS HABITUDES (feuille Habitudes)", "2. إعداد عاداتك (ورقة العادات)"),
    "Rename Habit 1..10 to your own habits in the Name column.": ("Remplacez Habitude 1 à 10 par vos propres habitudes.", "استبدل عادة 1 إلى 10 بعاداتك الخاصة."),
    "Set Active = No for rows you don't use — daily scores only count active habits.": ("Mettez Non dans la colonne Actif pour les lignes inutilisées : elles ne sont pas comptées.", "اختر لا في عمود نشط للصفوف غير المستعملة فلا تُحسب."),
    "Target and Start Date are for your reference; Color is a free label.": ("L’objectif, la date de début et la couleur sont de simples repères.", "الهدف وتاريخ البداية واللون للتذكير فقط."),
    "Current Streak, Best Streak, Total Completions and Completion Rate are automatic.": ("Les séries, le total et le taux de réussite se calculent seuls.", "تُحسب السلاسل والإجمالي ونسبة الإنجاز تلقائيًا."),
    "3. DASHBOARD": ("3. LE TABLEAU DE BORD", "3. لوحة المتابعة"),
    "Everything on the Dashboard updates live as you mark days.": ("Tout se met à jour quand vous marquez vos journées.", "يتحدث كل شيء عند تسجيل أيامك."),
    "Watch the streaks grow and the daily completion trend climb.": ("Suivez vos séries et l’évolution de votre réussite.", "تابع نمو سلاسلك وتطور إنجازك."),
    "4. MARKS LEGEND": ("4. LES MARQUES", "4. معنى العلامات"),
    "✓ = done (green)      x = missed (red)      blank = pending": ("✓ = fait (vert)      x = manqué (rouge)      vide = à venir", "✓ = تم (أخضر)      x = لم يتم (أحمر)      فارغ = قيد الانتظار"),
    "5. STREAKS": ("5. LES SÉRIES", "5. السلاسل"),
    "Current Streak = consecutive ✓ days ending today.": ("Série en cours = jours ✓ de suite jusqu’à aujourd’hui.", "السلسلة الحالية = أيام ✓ متتالية حتى اليوم."),
    "An unmarked today never breaks a streak; a marked x or a skipped day does.": ("Une journée en cours encore vide ne casse pas la série ; un x ou un jour oublié, si.", "يوم لم يُسجَّل بعد لا يقطع السلسلة، أما x أو يوم فائت فيقطعها."),
    "Best Streak = your longest ✓ run in this file.": ("Meilleure série = la plus longue suite de ✓ du fichier.", "أفضل سلسلة = أطول تتابع ✓ في هذا الملف."),
    "6. ADDING A NEW MONTH": ("6. AJOUTER UN MOIS", "6. إضافة شهر جديد"),
    "For a fresh month, ask the assistant to generate a new tracker.": ("Pour un nouveau mois, demandez un nouveau suivi à l’assistant.", "لشهر جديد اطلب من المساعد إنشاء ملف جديد."),
    "To extend by hand: select the Tracker's last row, drag-fill down, then": ("À la main : recopiez vers le bas la dernière ligne du suivi, puis", "يدويًا: اسحب آخر صف في المتابعة إلى الأسفل، ثم"),
    "unhide the Calc sheet (right-click a tab → Unhide) and drag its helper": ("affichez la feuille Calculs (clic droit sur un onglet) et étirez ses", "أظهر ورقة الحسابات (بالنقر الأيمن على إحدى الأوراق) واسحب"),
    "columns C..L down the same number of rows so streaks keep counting.": ("colonnes C à L du même nombre de lignes.", "أعمدتها من C إلى L بعدد الصفوف نفسه."),
    "7. PROTECTION": ("7. VERROUILLAGE", "7. الحماية"),
    "Formula cells are locked against accidental edits.": ("Les cellules calculées sont verrouillées.", "الخلايا المحسوبة مقفلة."),
    "Review → Unprotect Sheet (no password) removes the lock if you need to.": ("Révision → Ôter la protection de la feuille retire le verrou (sans mot de passe).", "يمكن إزالة القفل من مراجعة ← إلغاء حماية الورقة (دون كلمة مرور)."),
    "Total ✓": ("Nombre de ✓", "إجمالي ✓"),
    "✓ This Month": ("✓ ce mois-ci", "✓ هذا الشهر"),
    "Rate (attention mask)": ("Taux des habitudes actives", "نسبة العادات النشطة"),
    "Active flags (1 = habit active) — N1 = number of active habits": ("Habitudes actives (1 = active), nombre en N1", "العادات النشطة (1 = نشطة) وعددها في N1"),
    "P1 = today's row position · P2 = days elapsed in month 1": ("P1 = ligne du jour · P2 = jours écoulés du premier mois", "P1 = صف اليوم · P2 = الأيام المنقضية من الشهر الأول"),
    "Streak helpers run 1:1 with Tracker rows; stats tables below": ("Calcul des séries, une ligne par jour ; totaux en dessous", "حساب السلاسل، صف لكل يوم، والإحصاءات في الأسفل"),
    # Meal planner
    "Meals Planned": ("Repas prévus", "الوجبات المخططة"),
    "Meals Planned per Day": ("Repas prévus par jour", "الوجبات المخططة لكل يوم"),
    "Weekly Meal Plan": ("Menu de la semaine", "وجبات الأسبوع"),
    "Unit": ("Unité", "الوحدة"),
    "g · kg · ml · L · pcs · pack": ("g · kg · ml · L · pièces · paquet", "g · kg · ml · L · قطعة · علبة"),
    "Invalid unit": ("Unité inconnue", "وحدة غير معروفة"),
    "Pick one of the listed units.": ("Choisissez une unité de la liste.", "اختر وحدة من القائمة."),
    "Have at Home": ("Déjà à la maison", "متوفر في المنزل"),
    "To Buy": ("À acheter", "للشراء"),
    "Items to Buy": ("Articles à acheter", "أغراض للشراء"),
    # Receivables, project plan, sales and payroll
    "Customer": ("Client", "العميل"),
    "Outstanding": ("Reste dû", "المبلغ المتبقي"),
    "Days Overdue": ("Jours de retard", "أيام التأخير"),
    "Accounts Receivable": ("Créances clients", "مستحقات العملاء"),
    "As Of": ("À la date du", "حتى تاريخ"),
    "Bucket": ("Tranche", "الفترة"),
    "Invoices": ("Factures", "الفواتير"),
    "Current (not due)": ("Non échu", "غير مستحق بعد"),
    "1-30 days": ("1-30 jours", "1-30 يومًا"),
    "31-60 days": ("31-60 jours", "31-60 يومًا"),
    "61-90 days": ("61-90 jours", "61-90 يومًا"),
    "Over 90 days": ("Plus de 90 jours", "أكثر من 90 يومًا"),
    "AR Summary": ("Résumé des créances", "ملخص المستحقات"),
    "Billed": ("Facturé", "المفوتر"),
    "Outstanding by Aging Bucket": (
        "Reste dû par tranche de retard",
        "المبلغ المتبقي حسب مدة التأخير",
    ),
    "Outstanding by Customer": ("Reste dû par client", "المبلغ المتبقي حسب العميل"),
    "Task": ("Tâche", "المهمة"),
    "Owner": ("Responsable", "المسؤول"),
    "Start": ("Début", "البداية"),
    "End": ("Fin", "النهاية"),
    "Duration (days)": ("Durée (jours)", "المدة (أيام)"),
    "Days Remaining": ("Jours restants", "الأيام المتبقية"),
    "Progress": ("Progrès", "التقدم"),
    "Milestone": ("Jalon", "مرحلة رئيسية"),
    "Project Plan": ("Plan de projet", "خطة المشروع"),
    "Total Tasks": ("Nombre de tâches", "عدد المهام"),
    "Completed Tasks": ("Tâches terminées", "المهام المكتملة"),
    "In Progress Tasks": ("Tâches en cours", "المهام قيد التنفيذ"),
    "Overdue Tasks": ("Tâches en retard", "المهام المتأخرة"),
    "Milestones": ("Jalons", "المراحل الرئيسية"),
    "Overall Completion": ("Avancement global", "التقدم العام"),
    "Task Durations (days)": ("Durée des tâches (jours)", "مدة المهام (أيام)"),
    "Project Deadline": ("Échéance du projet", "الموعد النهائي للمشروع"),
    "Days to Deadline": ("Jours avant l’échéance", "الأيام حتى الموعد النهائي"),
    "Blank task plan — type your tasks into the rows below; Duration, Days Remaining and the Summary update as the dates come in. Pick Status and Milestone from the dropdowns; overdue tasks turn red.": (
        "Saisissez vos tâches ci-dessous : durées et résumé sont calculés automatiquement. Les tâches en retard passent en rouge.",
        "أدخل مهامك أدناه: تُحسب المدد والملخص تلقائيًا. تظهر المهام المتأخرة بالأحمر.",
    ),
    "Enter each task once — Duration, Days Remaining and the Summary update automatically. Pick Status and Milestone from the dropdowns; overdue tasks turn red.": (
        "Saisissez chaque tâche une fois : durées et résumé sont calculés automatiquement. Les tâches en retard passent en rouge.",
        "أدخل كل مهمة مرة واحدة: تُحسب المدد والملخص تلقائيًا. تظهر المهام المتأخرة بالأحمر.",
    ),
    "Channel": ("Canal", "القناة"),
    "Quantity": ("Quantité", "الكمية"),
    "Unit Cost": ("Coût unitaire", "تكلفة الوحدة"),
    "Profit": ("Bénéfice", "الربح"),
    "Sales Log": ("Journal des ventes", "سجل المبيعات"),
    "Share of Revenue": ("Part du chiffre d’affaires", "الحصة من الإيرادات"),
    "Revenue by Product": ("Chiffre d’affaires par produit", "الإيرادات حسب المنتج"),
    "Revenue by Channel": ("Chiffre d’affaires par canal", "الإيرادات حسب القناة"),
    "Revenue by Month": ("Chiffre d’affaires par mois", "الإيرادات حسب الشهر"),
    "Sales Analysis": ("Analyse des ventes", "تحليل المبيعات"),
    "Sales Logged": ("Ventes enregistrées", "المبيعات المسجلة"),
    "Total Revenue": ("Chiffre d’affaires total", "مجموع الإيرادات"),
    "Average Order Value": ("Panier moyen", "متوسط قيمة الطلب"),
    "Total Profit": ("Bénéfice total", "مجموع الربح"),
    "Role": ("Poste", "الوظيفة"),
    "Basis": ("Base", "الأساس"),
    "Rate": ("Taux", "الأجر"),
    "Hours": ("Heures", "الساعات"),
    "OT Hours": ("Heures sup.", "ساعات إضافية"),
    "Gross Pay": ("Salaire brut", "الأجر الإجمالي"),
    "Tax Rate": ("Taux d’impôt", "نسبة الضريبة"),
    "Tax": ("Impôt", "الضريبة"),
    "Deductions": ("Retenues", "الاقتطاعات"),
    "Net Pay": ("Salaire net", "الأجر الصافي"),
    "Totals": ("Totaux", "المجاميع"),
    "Payroll Register": ("Registre de paie", "كشف الرواتب"),
    "Gross Pay by Employee": ("Salaire brut par employé", "الأجر الإجمالي لكل موظف"),
    "Pay Period": ("Période de paie", "فترة الأجر"),
    "Pay Date": ("Date de paiement", "تاريخ الدفع"),
    # Timesheet
    "Project": ("Projet", "المشروع"),
    "Total Hours": ("Total des heures", "مجموع الساعات"),
    "ASSUMPTIONS": ("HYPOTHÈSES", "الافتراضات"),
    "Hourly Rate": ("Taux horaire", "أجر الساعة"),
    "Overtime Threshold (Hours/Week)": (
        "Seuil des heures supplémentaires (heures/semaine)",
        "حد الساعات الإضافية (ساعة/أسبوع)",
    ),
    "Overtime Multiplier": (
        "Majoration des heures supplémentaires",
        "معامل الساعات الإضافية",
    ),
    "PAY SUMMARY": ("RÉSUMÉ DE LA PAIE", "ملخص الأجر"),
    "Regular Hours": ("Heures normales", "الساعات العادية"),
    "Overtime Hours": ("Heures supplémentaires", "الساعات الإضافية"),
    "Regular Pay": ("Paie des heures normales", "أجر الساعات العادية"),
    "Overtime Pay": ("Paie des heures supplémentaires", "أجر الساعات الإضافية"),
    "Total Pay": ("Paie totale", "مجموع الأجر"),
    "Enter hours per day — Total Hours, day totals and pay compute automatically. "
    "Days you didn't work stay blank.": (
        "Saisissez les heures par jour : les totaux et la paie sont calculés "
        "automatiquement. Laissez vides les jours non travaillés.",
        "أدخل ساعات كل يوم: تُحسب المجاميع والأجر تلقائيًا. اترك الأيام التي لم تعمل فيها فارغة.",
    ),
    # Subscriptions
    "Subscription Tracker": ("Suivi des abonnements", "متابعة الاشتراكات"),
    "Name": ("Nom", "الاسم"),
    "Cycle": ("Périodicité", "الدورية"),
    "Next Renewal": ("Prochaine échéance", "التجديد القادم"),
    "Days to Renewal": ("Jours restants", "الأيام المتبقية"),
    "Monthly Equivalent": ("Équivalent mensuel", "ما يعادله شهريًا"),
    "Yearly Equivalent": ("Équivalent annuel", "ما يعادله سنويًا"),
    "Status": ("Statut", "الحالة"),
    "Total (Active)": ("Total (actifs)", "المجموع (النشطة)"),
    "Spend Summary": ("Résumé des dépenses", "ملخص المصاريف"),
    "Metric": ("Indicateur", "المؤشر"),
    "Active / Cancelled Counts": ("Nombre d’actifs / résiliés", "عدد النشطة / الملغاة"),
    "Total Monthly Spend (Active)": (
        "Dépense mensuelle totale (actifs)",
        "مجموع المصاريف الشهرية (النشطة)",
    ),
    "Total Yearly Spend (Active)": (
        "Dépense annuelle totale (actifs)",
        "مجموع المصاريف السنوية (النشطة)",
    ),
    "Average Monthly per Active Sub": (
        "Moyenne mensuelle par abonnement actif",
        "المتوسط الشهري لكل اشتراك نشط",
    ),
    "Next Renewal (Earliest)": (
        "Prochaine échéance (la plus proche)",
        "أقرب تجديد",
    ),
    "Priciest Yearly Cost": ("Coût annuel le plus élevé", "أعلى تكلفة سنوية"),
    "Yearly Cost by Subscription": (
        "Coût annuel par abonnement",
        "التكلفة السنوية لكل اشتراك",
    ),
    "Billing cycle": ("Périodicité", "الدورية"),
    "monthly / quarterly / yearly / weekly.": (
        "mensuel / trimestriel / annuel / hebdo.",
        "شهري / ربع سنوي / سنوي / أسبوعي.",
    ),
    "Invalid cycle": ("Périodicité non valide", "دورية غير صالحة"),
    "Pick one of: monthly, quarterly, yearly, weekly (the equivalent columns key on "
    "the exact wording).": (
        "Choisissez mensuel, trimestriel, annuel ou hebdo : les équivalents en dépendent.",
        "اختر شهري أو ربع سنوي أو سنوي أو أسبوعي: تعتمد الحسابات على هذه الكلمات.",
    ),
    "Active counts toward the totals; Cancelled does not.": (
        "Un abonnement actif compte dans les totaux, un abonnement résilié non.",
        "يُحسب الاشتراك النشط في المجاميع، ولا يُحسب الملغى.",
    ),
    "Invalid status": ("Statut non valide", "حالة غير صالحة"),
    "Pick Active or Cancelled (the SUMIF totals key on it).": (
        "Choisissez Actif ou Résilié : les totaux en dépendent.",
        "اختر نشط أو ملغى: تعتمد المجاميع على هذه الكلمة.",
    ),
    # Inventory
    "1. ADDING A NEW ITEM — the Inventory tab": (
        "1. AJOUTER UN ARTICLE (feuille Inventaire)",
        "1. إضافة غرض جديد (ورقة المخزون)",
    ),
    "2. UPDATES AS THINGS CHANGE": ("2. METTRE À JOUR", "2. التحديث عند التغيير"),
    "3. LOW STOCK ALERTS": ("3. ALERTES DE STOCK BAS", "3. تنبيهات المخزون المنخفض"),
    "4. LENDING THINGS OUT": ("4. PRÊTER UN ARTICLE", "4. إعارة الأغراض"),
    "5. WARRANTY WATCH": ("5. SUIVI DES GARANTIES", "5. متابعة الضمان"),
    "6. THE DASHBOARD": ("6. LE TABLEAU DE BORD", "6. لوحة المتابعة"),
    "50 rows are pre-wired — you never need to set up formulas. To go beyond 50: select the last row,": (
        "50 lignes sont prêtes, sans formule à écrire. Pour aller plus loin : sélectionnez la dernière ligne,",
        "يوجد 50 صفًا جاهزًا دون كتابة أي صيغة. لتجاوزها: حدد الصف الأخير،",
    ),
    "drag-fill it down, then unhide the Calc tab (right-click a tab → Unhide) and drag its helper columns C..J": (
        "recopiez-la vers le bas, affichez la feuille Calculs (clic droit sur un onglet) et étirez ses colonnes C à J",
        "واسحبه إلى الأسفل، ثم أظهر ورقة الحسابات (بالنقر الأيمن على إحدى الأوراق) واسحب أعمدتها من C إلى J",
    ),
    "down the same number of rows so the Dashboard rankings keep working.": (
        "du même nombre de lignes pour que les classements restent justes.",
        "بعدد الصفوف نفسه لتبقى الترتيبات صحيحة.",
    ),
    "Brand / Model": ("Marque / Modèle", "العلامة / الطراز"),
    "C = Top-5 rank key (value + ROW()/1e6 tie-break) · D = recency rank (1 = newest) · E = Lent Out rank": (
        "Classement par valeur, par date d’ajout et par prêt",
        "الترتيب حسب القيمة وتاريخ الإضافة والإعارة",
    ),
    "F/G/H = lending display values · I/J = category/status display sanitizers": (
        "Valeurs affichées pour les prêts, les catégories et les statuts",
        "القيم المعروضة للإعارة والفئات والحالات",
    ),
    "Condition": ("État", "حالة الغرض"),
    "Current Value": ("Valeur actuelle", "القيمة الحالية"),
    "Date Lent": ("Date du prêt", "تاريخ الإعارة"),
    "Lent Date": ("Date du prêt", "تاريخ الإعارة"),
    "Days Out": ("Jours de prêt", "أيام الإعارة"),
    "Days Owned": ("Jours depuis l’achat", "أيام الملكية"),
    "Days Owned counts itself from the Purchase Date.": (
        "Les jours depuis l’achat se calculent seuls.",
        "تُحسب أيام الملكية تلقائيًا من تاريخ الشراء.",
    ),
    "Enter Quantity, Purchase Date and Purchase Price — everything else is optional.": (
        "Indiquez la quantité, la date et le prix d’achat ; le reste est facultatif.",
        "أدخل الكمية وتاريخ الشراء وسعره، والباقي اختياري.",
    ),
    "Enter Warranty Until dates when items have coverage.": (
        "Indiquez la date de fin de garantie des articles couverts.",
        "أدخل تاريخ انتهاء الضمان للأغراض المشمولة به.",
    ),
    "Every card, chart and list updates live — never type on the Dashboard.": (
        "Tout se met à jour seul : n’écrivez rien dans le tableau de bord.",
        "يتحدث كل شيء تلقائيًا: لا تكتب شيئًا في لوحة المتابعة.",
    ),
    "Give an item a Min Stock Level (e.g. keep at least 2 spare phone chargers).": (
        "Donnez un stock minimum à un article (par exemple 2 chargeurs).",
        "حدد حدًا أدنى لغرض ما (مثل شاحنين احتياطيين).",
    ),
    "Go to the first empty row and type the item's name in the Item Name column.": (
        "Écrivez le nom de l’article sur la première ligne vide.",
        "اكتب اسم الغرض في أول صف فارغ.",
    ),
    "Hidden helpers — rows run 1:1 with the Inventory sheet.": (
        "Calculs masqués : une ligne par ligne de l’inventaire.",
        "حسابات مخفية: صف مقابل كل صف في المخزون.",
    ),
    "How to Use Your Inventory Tracker": (
        "Utiliser votre inventaire",
        "كيفية استخدام المخزون",
    ),
    "In Stock = you have it · Lent Out = with someone · Sold / Lost / Retired = no longer active.": (
        "En stock = chez vous · Prêté = chez quelqu’un · Vendu, Perdu, Retiré = plus suivi.",
        "متوفر = لديك · معار = لدى شخص آخر · مباع أو مفقود أو مستبعد = لم يعد متابعًا.",
    ),
    "Item ID": ("Numéro", "الرقم"),
    "Item Name": ("Article", "الغرض"),
    "Items": ("Articles", "الأغراض"),
    "Items Lent Out": ("Articles prêtés", "الأغراض المعارة"),
    "Items Tracked": ("Articles suivis", "الأغراض المسجلة"),
    "Items by Category": ("Articles par catégorie", "الأغراض حسب الفئة"),
    "Items by Location": ("Articles par emplacement", "الأغراض حسب المكان"),
    "LENT OUT NOW": ("PRÊTÉS EN CE MOMENT", "معارة حاليًا"),
    "Last Updated": ("Mise à jour", "آخر تحديث"),
    "Lent Rank": ("Rang de prêt", "ترتيب الإعارة"),
    "Lent To": ("Prêté à", "معار إلى"),
    "Location": ("Emplacement", "المكان"),
    "Low Stock Items": ("Articles en stock bas", "أغراض مخزونها منخفض"),
    "Min Stock": ("Stock minimum", "الحد الأدنى"),
    "New / Excellent / Good / Fair / Poor.": (
        "Neuf, Excellent, Bon, Correct ou Mauvais.",
        "جديد أو ممتاز أو جيد أو مقبول أو سيئ.",
    ),
    "Not in the category list": ("Catégorie inconnue", "فئة غير معروفة"),
    "Not in the location list": ("Emplacement inconnu", "مكان غير معروف"),
    "OVERVIEW": ("VUE D’ENSEMBLE", "نظرة عامة"),
    "One category per row. Add a new row and it appears in the Inventory dropdown instantly — the Items column counts itself.": (
        "Une catégorie par ligne. Elle apparaît aussitôt dans la liste de l’inventaire.",
        "فئة في كل صف، وتظهر فورًا في قائمة المخزون.",
    ),
    "Your storage places, one per row. New rows join the Inventory Location dropdown automatically.": (
        "Un emplacement par ligne. Il apparaît aussitôt dans la liste de l’inventaire.",
        "مكان في كل صف، ويظهر فورًا في قائمة المخزون.",
    ),
    "Pick a Category and a Location from the dropdowns; type the Brand / Model if you know it.": (
        "Choisissez une catégorie et un emplacement ; ajoutez la marque si vous la connaissez.",
        "اختر الفئة والمكان، واكتب العلامة أو الطراز إن عرفته.",
    ),
    "Pick a category from the list, or add it on the Categories tab.": (
        "Choisissez une catégorie de la liste ou ajoutez-la dans la feuille Catégories.",
        "اختر فئة من القائمة أو أضفها في ورقة الفئات.",
    ),
    "Pick a category. New one? Add it on the Categories tab first — it appears here instantly.": (
        "Choisissez une catégorie. Pour en créer une, ajoutez-la d’abord dans la feuille Catégories.",
        "اختر فئة. لإنشاء فئة جديدة أضفها أولًا في ورقة الفئات.",
    ),
    "Pick a location from the list, or add it on the Locations tab.": (
        "Choisissez un emplacement de la liste ou ajoutez-le dans la feuille Emplacements.",
        "اختر مكانًا من القائمة أو أضفه في ورقة الأماكن.",
    ),
    "Where the item lives. Add new places on the Locations tab.": (
        "L’endroit où se trouve l’article. Ajoutez les nouveaux dans la feuille Emplacements.",
        "مكان وجود الغرض. أضف الأماكن الجديدة في ورقة الأماكن.",
    ),
    "Pick one of: In Stock, Lent Out, Sold, Lost, Retired (the lending tracker depends on the exact wording).": (
        "Choisissez En stock, Prêté, Vendu, Perdu ou Retiré.",
        "اختر متوفر أو معار أو مباع أو مفقود أو مستبعد.",
    ),
    "Purchase Date": ("Date d’achat", "تاريخ الشراء"),
    "Purchase Price": ("Prix d’achat", "سعر الشراء"),
    "RECENTLY ADDED": ("AJOUTS RÉCENTS", "أضيفت مؤخرًا"),
    "Rank": ("Rang", "الترتيب"),
    "Recency": ("Ajout récent", "الأحدث"),
    "Serial Number": ("Numéro de série", "الرقم التسلسلي"),
    "Set the item's Status to Lent Out (dropdown), then fill Lent To and Date Lent.": (
        "Choisissez le statut Prêté, puis indiquez à qui et à quelle date.",
        "اختر الحالة «معار» ثم اكتب اسم المستعير والتاريخ.",
    ),
    "Stamp Last Updated with today's date whenever you edit a row (seeded rows carry today's date).": (
        "Indiquez la date du jour dans Mise à jour quand vous modifiez une ligne.",
        "اكتب تاريخ اليوم في «آخر تحديث» عند تعديل صف.",
    ),
    "The Dashboard counts expiries in the next 60 days.": (
        "Le tableau de bord compte les garanties qui expirent dans les 60 jours.",
        "تعرض لوحة المتابعة عدد الضمانات المنتهية خلال 60 يومًا.",
    ),
    "The Dashboard's Low Stock Items counter lights up the same moment.": (
        "Le tableau de bord signale aussitôt le stock bas.",
        "تنبهك لوحة المتابعة فورًا إلى المخزون المنخفض.",
    ),
    "The Item ID (INV-001…), Total Purchase Value, Total Current Value and Days Owned fill in automatically.": (
        "Le numéro (INV-001…), les valeurs totales et les jours depuis l’achat se remplissent seuls.",
        "يُملأ الرقم (INV-001…) والقيم الإجمالية وأيام الملكية تلقائيًا.",
    ),
    "The Status cell turns gold, the Dashboard counts it, and the Lent Out Now list shows": (
        "Le statut passe en jaune et le tableau de bord indique",
        "يظهر الوضع بالأصفر وتعرض لوحة المتابعة",
    ),
    "who has it, since when, and for how many days.": (
        "qui a l’article, depuis quand et pour combien de jours.",
        "من لديه الغرض ومنذ متى وكم يومًا.",
    ),
    "The date turns orange inside the 60 days before expiry and red text once expired.": (
        "La date passe en orange 60 jours avant la fin, puis en rouge.",
        "يظهر التاريخ بالبرتقالي قبل 60 يومًا من انتهائه ثم بالأحمر.",
    ),
    "This tab is documentation — every cell is locked. The Inventory, Dashboard, Categories, Locations and (hidden) Calc tabs do the actual work.": (
        "Cette feuille est un mode d’emploi ; ses cellules sont verrouillées.",
        "هذه الورقة دليل استخدام وخلاياها مقفلة.",
    ),
    "Today": ("Aujourd’hui", "اليوم"),
    "Top 5 and the values skip Sold, Lost and Retired items; the pie breaks items down by": (
        "Le top 5 et les valeurs ignorent les articles vendus, perdus ou retirés. Les graphiques montrent les articles",
        "لا يشمل ترتيب الأعلى قيمة والمجاميع ما بيع أو فُقد أو استُبعد. تعرض الرسوم الأغراض",
    ),
    "category and the bar chart by location; Recently Added lists your newest rows.": (
        "par catégorie et par emplacement ; les ajouts récents sont vos dernières lignes.",
        "حسب الفئة والمكان، وتعرض الإضافات الأخيرة أحدث الصفوف.",
    ),
    "TOP 5 MOST VALUABLE ITEMS": ("LES 5 ARTICLES LES PLUS CHERS", "أغلى 5 أغراض"),
    "Top Value": ("Valeur la plus haute", "أعلى قيمة"),
    "Total Current Value": ("Valeur actuelle totale", "إجمالي القيمة الحالية"),
    "Total Purchase Value": ("Valeur d’achat totale", "إجمالي قيمة الشراء"),
    "Type a name in the first empty row and fill what you know — the ID, values and Dashboard update automatically. See the Instructions tab.": (
        "Écrivez un nom sur la première ligne vide et complétez ce que vous savez. Voir la feuille Mode d’emploi.",
        "اكتب اسمًا في أول صف فارغ وأكمل ما تعرفه. راجع ورقة التعليمات.",
    ),
    "Unique Item Names": ("Noms différents", "الأسماء المختلفة"),
    "Units In Stock": ("Unités en stock", "الوحدات المتوفرة"),
    "Unrealized Gain / Loss": (
        "Plus-value ou moins-value",
        "الربح أو الخسارة غير المحققة",
    ),
    "Update Quantity when you buy or use items; update Current Value when prices move.": (
        "Changez la quantité après un achat ou une utilisation, et la valeur actuelle quand les prix bougent.",
        "عدّل الكمية عند الشراء أو الاستعمال، والقيمة الحالية عند تغير الأسعار.",
    ),
    "Warranty Expiring (60 days)": (
        "Garanties expirant sous 60 jours",
        "ضمانات تنتهي خلال 60 يومًا",
    ),
    "Warranty Until": ("Fin de garantie", "انتهاء الضمان"),
    "When it comes back, set Status back to In Stock and clear Lent To / Date Lent.": (
        "À son retour, remettez le statut En stock et effacez le nom et la date.",
        "عند عودته أعد الحالة إلى «متوفر» وامسح الاسم والتاريخ.",
    ),
    "When its Qty drops to or below that level, the Qty cell turns red on the Inventory tab.": (
        "Quand la quantité atteint ce niveau, elle passe en rouge dans l’inventaire.",
        "عند بلوغ الكمية هذا الحد تظهر بالأحمر في المخزون.",
    ),
    "Notes": ("Notes", "ملاحظات"),
    "Inventory Tracker": ("Inventaire", "المخزون"),
    "Electronics": ("Électronique", "إلكترونيات"),
    "Clothing": ("Vêtements", "ملابس"),
    "Kitchen": ("Cuisine", "مطبخ"),
    "Furniture": ("Meubles", "أثاث"),
    "Tools": ("Outils", "أدوات"),
    "Books": ("Livres", "كتب"),
    "Sports": ("Sport", "رياضة"),
    "Home Office": ("Bureau", "مكتب المنزل"),
    "Living Room": ("Salon", "غرفة المعيشة"),
    "Bedroom": ("Chambre", "غرفة النوم"),
    "Bathroom": ("Salle de bain", "الحمام"),
    "Garage": ("Garage", "المرآب"),
    "Storage Unit": ("Débarras", "المخزن"),
    # Event planner
    "Event Name": ("Nom de l’événement", "اسم المناسبة"),
    "Event Date": ("Date de l’événement", "تاريخ المناسبة"),
    "Venue": ("Lieu", "المكان"),
    "Guest Count": ("Nombre d’invités", "عدد المدعوين"),
    "Budget Total": ("Budget total", "الميزانية الإجمالية"),
    "Budget Utilization": ("Budget utilisé", "نسبة استخدام الميزانية"),
    "Remaining Budget": ("Budget restant", "الميزانية المتبقية"),
    "Days Until Event": ("Jours avant l’événement", "الأيام المتبقية للمناسبة"),
    "Days Until Due": ("Jours restants", "الأيام المتبقية"),
    "Planning Status": ("État des préparatifs", "حالة التحضيرات"),
    "Guests Confirmed": ("Invités confirmés", "المدعوون المؤكدون"),
    "Expected Attendees": ("Personnes attendues", "الحضور المتوقع"),
    "Tasks Complete": ("Avancement des tâches", "نسبة إنجاز المهام"),
    "Tasks Done": ("Tâches terminées", "المهام المكتملة"),
    "Guest": ("Invité(e)", "المدعو"),
    "RSVP": ("Réponse", "الرد"),
    "Plus Ones": ("Personnes en plus", "المرافقون"),
    "Plus Ones (Confirmed)": ("Personnes en plus (confirmées)", "المرافقون (المؤكدون)"),
    "RSVP Summary": ("Résumé des réponses", "ملخص الردود"),
    "Declined": ("Refus", "اعتذروا"),
    "Total On List": ("Total sur la liste", "المجموع في القائمة"),
    "Vendor": ("Prestataire", "مقدم الخدمة"),
    "Vendor Costs": ("Coût des prestataires", "تكاليف مقدمي الخدمات"),
    "Total Vendor Costs": (
        "Coût total des prestataires",
        "مجموع تكاليف مقدمي الخدمات",
    ),
    "Deposit Paid": ("Acompte versé", "العربون المدفوع"),
    "Balance Due": ("Reste à payer", "المبلغ المتبقي"),
    "Total Deposits Paid": ("Total des acomptes", "مجموع العربون المدفوع"),
    "Total Balance Due": ("Total restant à payer", "مجموع المبلغ المتبقي"),
    "Done": ("Fait", "منجزة"),
    "Mark tasks done with the Yes/No dropdown — % Complete recalculates. Days Until Due is live; negative (red) means the due date has passed.": (
        "Indiquez Oui quand une tâche est faite. Un nombre de jours négatif (rouge) signale une échéance dépassée.",
        "اختر «نعم» عند إنجاز المهمة. العدد السالب (بالأحمر) يعني أن الموعد قد فات.",
    ),
    "Pick Yes/No/Pending from the RSVP dropdown — colors and the tallies below the table update automatically. Plus Ones counts extra people for confirmed guests.": (
        "Choisissez Oui, Non ou En attente : les couleurs et le résumé se mettent à jour. Les personnes en plus comptent pour les invités confirmés.",
        "اختر نعم أو لا أو قيد الانتظار: تتحدث الألوان والملخص تلقائيًا. يُحسب المرافقون للمدعوين المؤكدين.",
    ),
    "The countdown, RSVP tallies, vendor costs and task progress below are live — they update as you edit the Guests, Vendors and Tasks sheets.": (
        "Ces chiffres se mettent à jour quand vous modifiez les feuilles Invités, Prestataires et Tâches.",
        "تتحدث هذه الأرقام عند تعديل أوراق المدعوين ومقدمي الخدمات والمهام.",
    ),
    # Shift schedule
    "Staff": ("Personnel", "الموظفون"),
    "Staff Member": ("Employé(e)", "الموظف"),
    "Weekly Hours": ("Heures par semaine", "ساعات الأسبوع"),
    "Shift Codes": ("Codes des horaires", "رموز المناوبات"),
    "Shift code": ("Code horaire", "رمز المناوبة"),
    "Code": ("Code", "الرمز"),
    "Label": ("Libellé", "الوصف"),
    "Not in the code list": ("Code inconnu", "رمز غير معروف"),
    "Add the code on the Codes tab first — the dropdown picks it up automatically.": (
        "Ajoutez d’abord le code dans la feuille Codes.",
        "أضف الرمز أولًا في ورقة الرموز.",
    ),
    "Pick a code from the Codes tab (blank = not scheduled).": (
        "Choisissez un code de la feuille Codes (vide = non prévu).",
        "اختر رمزًا من ورقة الرموز (فارغ = غير مجدول).",
    ),
    "Pick shift codes on the grid (dropdown) — Weekly Hours and the day totals update from the Codes tab.": (
        "Choisissez les codes dans la grille : les heures et les totaux se calculent seuls.",
        "اختر الرموز في الجدول: تُحسب الساعات والمجاميع تلقائيًا.",
    ),
    "Hidden calculation sheet — per-day code→hours translations.": (
        "Feuille de calcul masquée : heures par jour.",
        "ورقة حساب مخفية: الساعات لكل يوم.",
    ),
    "The code → label → hours reference. The Rota dropdowns and the weekly-hours math read this tab live — edit hours here and the rota recalculates.": (
        "Codes, libellés et heures du planning. Modifiez les heures ici et le planning est recalculé.",
        "رموز الجدول وأوصافها وساعاتها. عدّل الساعات هنا ليُحسب الجدول من جديد.",
    ),
    "Rows run 1:1 with the Rota: each day cell looks its code up in Codes (column 3 = hours); column J sums the week and feeds the Rota's Weekly Hours column.": (
        "Une ligne par personne du planning : heures de chaque jour, puis total de la semaine.",
        "صف لكل موظف في الجدول: ساعات كل يوم ثم مجموع الأسبوع.",
    ),
    # Leave tracker
    "Department": ("Service", "القسم"),
    "Entitlement (Days)": ("Droits (jours)", "الرصيد السنوي (أيام)"),
    "Carried Over (Days)": ("Reportés (jours)", "المرحّلة (أيام)"),
    "Booked (Days)": ("Réservés (jours)", "المحجوزة (أيام)"),
    "Taken (Days)": ("Pris (jours)", "المستهلكة (أيام)"),
    "Planned (Days)": ("Prévus (jours)", "المخططة (أيام)"),
    "Remaining (Days)": ("Restants (jours)", "المتبقية (أيام)"),
    "Booked Days": ("Jours réservés", "الأيام المحجوزة"),
    "Remaining Days": ("Jours restants", "الأيام المتبقية"),
    "Utilization": ("Utilisation", "نسبة الاستخدام"),
    "Duration (Days)": ("Durée (jours)", "المدة (أيام)"),
    "Type": ("Type", "النوع"),
    "Leave type": ("Type de congé", "نوع الإجازة"),
    "Edit Entitlement and Carried Over, and log bookings on the Leave Log tab — Booked, "
    "Taken, Planned, Remaining and Utilization update automatically.": (
        "Modifiez les droits et les jours reportés, et ajoutez les congés dans la feuille Congés.",
        "عدّل الرصيد السنوي والأيام المرحّلة، وأضف الإجازات في ورقة الإجازات.",
    ),
    "One row per booking — Duration and the Balances tab fill themselves in. Status: Taken "
    "(already happened), Planned or Cancelled (uses no days).": (
        "Une ligne par congé. Statut : Pris (déjà passé), Prévu ou Annulé (ne compte pas).",
        "صف لكل إجازة. الحالة: مستهلكة (انتهت) أو مخططة أو ملغاة (لا تُحسب).",
    ),
    "Pick the person taking the leave.": (
        "Choisissez la personne en congé.",
        "اختر الشخص صاحب الإجازة.",
    ),
    "Not on the Balances tab": ("Absent de la feuille Soldes", "غير موجود في ورقة الأرصدة"),
    "Add the employee on the Balances tab first — the dropdown picks them up automatically.": (
        "Ajoutez d’abord la personne dans la feuille Soldes.",
        "أضف الموظف أولًا في ورقة الأرصدة.",
    ),
    "Vacation, Sick, Unpaid — or the request's own words.": (
        "Congés payés, maladie, sans solde ou les types de la demande.",
        "إجازة سنوية أو مرضية أو بدون راتب، أو الأنواع المذكورة في الطلب.",
    ),
    "Pick Taken, Planned or Cancelled.": (
        "Choisissez Pris, Prévu ou Annulé.",
        "اختر مستهلكة أو مخططة أو ملغاة.",
    ),
    "Taken = the leave already happened · Planned = booked ahead · Cancelled = uses no days.": (
        "Pris = déjà passé · Prévu = à venir · Annulé = ne compte pas.",
        "مستهلكة = انتهت · مخططة = قادمة · ملغاة = لا تُحسب.",
    ),
    # Shared expenses
    "Balance": ("Solde", "الرصيد"),
    "Balances & Settlement": ("Soldes et remboursements", "الأرصدة والتسوية"),
    "Balances by Member (positive = is owed)": (
        "Solde par membre (positif = à recevoir)",
        "الرصيد حسب العضو (الموجب = له)",
    ),
    "Member": ("Membre", "العضو"),
    "Member Balances": ("Soldes des membres", "أرصدة الأعضاء"),
    "From (owes)": ("De (doit)", "من (عليه)"),
    "To (receives)": ("À (reçoit)", "إلى (له)"),
    "Settlement Suggestions": ("Remboursements proposés", "التسويات المقترحة"),
    "Share Owed": ("Part due", "الحصة المستحقة"),
    "Shares": ("Parts", "الحصص"),
    "Unknown member": ("Membre inconnu", "عضو غير معروف"),
    "Pick the group member who paid.": ("Choisissez la personne qui a payé.", "اختر من دفع."),
    "Pick one of the members listed on the Summary sheet.": (
        "Choisissez un membre de la feuille Résumé.",
        "اختر عضوًا من ورقة الملخص.",
    ),
    "Add or edit shared costs below — pick the payer from the dropdown. The Summary sheet "
    "recalculates who owes whom instantly.": (
        "Ajoutez les dépenses communes et choisissez qui a payé : la feuille Résumé calcule qui doit combien à qui.",
        "أضف المصاريف المشتركة واختر من دفع: تحسب ورقة الملخص من عليه لمن وكم.",
    ),
    "Hidden helpers — rows run 1:1 with the Expenses sheet.": (
        "Calculs masqués : une ligne par ligne de la feuille Dépenses.",
        "حسابات مخفية: صف مقابل كل صف في ورقة المصاريف.",
    ),
    # KPI report
    "KPI Scorecard": ("Tableau de bord des indicateurs", "لوحة مؤشرات الأداء"),
    "KPI": ("Indicateur", "المؤشر"),
    "Actual": ("Réel", "الفعلي"),
    "Variance": ("Écart", "الفرق"),
    "Variance %": ("Écart %", "الفرق %"),
    "Attainment": ("Atteinte", "نسبة التحقيق"),
    "Better When": ("Mieux si", "الأفضل"),
    "KPIs On Track": ("Indicateurs atteints", "مؤشرات محققة"),
    "KPIs on Watch": ("Indicateurs à surveiller", "مؤشرات تحت المراقبة"),
    "KPIs Missed": ("Indicateurs non atteints", "مؤشرات غير محققة"),
    "Average Attainment": ("Atteinte moyenne", "متوسط نسبة التحقيق"),
    "Currency KPIs": ("Indicateurs en montant", "مؤشرات مالية"),
    "Percentage KPIs": ("Indicateurs en pourcentage", "مؤشرات بالنسبة المئوية"),
    "Duration KPIs (days)": ("Indicateurs de durée (jours)", "مؤشرات المدة (أيام)"),
    "Duration KPIs (hours)": ("Indicateurs de durée (heures)", "مؤشرات المدة (ساعات)"),
    "Number KPIs": ("Indicateurs en nombre", "مؤشرات عددية"),
    "Target vs Actual — Currency KPIs": (
        "Objectif et réel — montants",
        "الهدف والفعلي — مؤشرات مالية",
    ),
    "Target vs Actual — Percentage KPIs": (
        "Objectif et réel — pourcentages",
        "الهدف والفعلي — النسب المئوية",
    ),
    "Target vs Actual — Duration KPIs (days)": (
        "Objectif et réel — durées (jours)",
        "الهدف والفعلي — المدة (أيام)",
    ),
    "Target vs Actual — Duration KPIs (hours)": (
        "Objectif et réel — durées (heures)",
        "الهدف والفعلي — المدة (ساعات)",
    ),
    "Target vs Actual — Number KPIs": (
        "Objectif et réel — nombres",
        "الهدف والفعلي — مؤشرات عددية",
    ),
    # Sales pipeline
    "Sales Pipeline": ("Pipeline commercial", "مسار المبيعات"),
    "Deal": ("Affaire", "الصفقة"),
    "Deals": ("Affaires", "الصفقات"),
    "Stage": ("Étape", "المرحلة"),
    "Probability": ("Probabilité", "الاحتمال"),
    "Weighted Value": ("Valeur pondérée", "القيمة المرجحة"),
    "Expected Close": ("Clôture prévue", "الإغلاق المتوقع"),
    "Days to Close": ("Jours restants", "الأيام المتبقية"),
    "Pipeline by Stage": ("Affaires par étape", "الصفقات حسب المرحلة"),
    "Open Pipeline Value": ("Valeur des affaires en cours", "قيمة الصفقات المفتوحة"),
    "Expected Value (Won + Weighted)": (
        "Valeur attendue (gagné + pondéré)",
        "القيمة المتوقعة (الرابحة + المرجحة)",
    ),
    "Overdue (Past Expected Close)": ("En retard (clôture dépassée)", "متأخرة عن موعد الإغلاق"),
    "Total Value": ("Valeur totale", "القيمة الإجمالية"),
    "% of Value": ("% de la valeur", "% من القيمة"),
    "Deal Value by Stage": ("Valeur des affaires par étape", "قيمة الصفقات حسب المرحلة"),
    # Shared
    "Amount": ("Montant", "المبلغ"),
    "Category": ("Catégorie", "الفئة"),
    "Date": ("Date", "التاريخ"),
    "Description": ("Description", "الوصف"),
    "Interest": ("Intérêts", "الفائدة"),
    "Item": ("Élément", "البند"),
    "Month": ("Mois", "الشهر"),
    "Other": ("Autre", "أخرى"),
    "Share": ("Part", "النسبة"),
    "Source": ("Source", "المصدر"),
    "Start Date": ("Date de début", "تاريخ البداية"),
    "Total": ("Total", "المجموع"),
    "Uncategorized": ("Sans catégorie", "بدون فئة"),
    "Value": ("Valeur", "القيمة"),
    "Income": ("Revenus", "الدخل"),
    "Total Expenses": ("Total des dépenses", "مجموع المصاريف"),
    "Opening Balance": ("Solde initial", "الرصيد الافتتاحي"),
    "Closing Balance": ("Solde final", "الرصيد الختامي"),
    "Invalid value": ("Valeur non valide", "قيمة غير صالحة"),
    # Invoice
    "INVOICE": ("FACTURE", "فاتورة"),
    "Invoice #": ("Facture n°", "رقم الفاتورة"),
    "Due Date": ("Échéance", "تاريخ الاستحقاق"),
    "From": ("Émetteur", "من"),
    "Bill To": ("Client", "إلى"),
    "Qty": ("Qté", "الكمية"),
    "Unit Price": ("Prix unitaire", "سعر الوحدة"),
    "Subtotal": ("Sous-total", "المجموع الفرعي"),
    "Discount": ("Remise", "الخصم"),
    "TOTAL DUE": ("TOTAL À PAYER", "المبلغ المستحق"),
    "Notes / Terms & Conditions": ("Notes et conditions", "ملاحظات وشروط"),
    # Budget
    "Total Income": ("Total des revenus", "مجموع الدخل"),
    "Net (Income - Expenses)": ("Solde (revenus - dépenses)", "الصافي (الدخل - المصاريف)"),
    "Savings Rate": ("Taux d’épargne", "معدل الادخار"),
    "Monthly Budget": ("Budget mensuel", "الميزانية الشهرية"),
    "Annual Budget": ("Budget annuel", "الميزانية السنوية"),
    "Weekly Budget": ("Budget hebdomadaire", "الميزانية الأسبوعية"),
    "Monthly Expenses": ("Dépenses mensuelles", "المصاريف الشهرية"),
    "Annual Expenses": ("Dépenses annuelles", "المصاريف السنوية"),
    "Weekly Expenses": ("Dépenses hebdomadaires", "المصاريف الأسبوعية"),
    "No income lines provided": ("Aucun revenu indiqué", "لم يُذكر أي دخل"),
    "No expense lines provided": ("Aucune dépense indiquée", "لم تُذكر أي مصاريف"),
    # Loan
    "Payment": ("Mensualité", "القسط"),
    "Principal": ("Capital", "أصل القرض"),
    "Remaining Balance": ("Capital restant dû", "الرصيد المتبقي"),
    "Loan Amortization Schedule": ("Tableau d’amortissement du prêt", "جدول سداد القرض"),
    "Loan Amount": ("Montant du prêt", "مبلغ القرض"),
    "Annual Interest Rate": ("Taux d’intérêt annuel", "معدل الفائدة السنوي"),
    "Term (Months)": ("Durée (mois)", "المدة (بالأشهر)"),
    "Monthly Payment": ("Mensualité", "القسط الشهري"),
    "Total Paid": ("Total payé", "مجموع المدفوعات"),
    "Total Interest": ("Total des intérêts", "مجموع الفوائد"),
    "Final Balance": ("Solde final", "الرصيد النهائي"),
    "Loan Summary": ("Résumé du prêt", "ملخص القرض"),
    # Savings goal
    "Savings Goal Growth": ("Progression de l’épargne", "تطور الادخار"),
    "Savings Goal": ("Objectif d’épargne", "هدف الادخار"),
    "Deposit": ("Versement", "الإيداع"),
    "% of Goal": ("% de l’objectif", "% من الهدف"),
    "Target": ("Objectif", "الهدف"),
    "Total Deposits": ("Total des versements", "مجموع الإيداعات"),
    "Total Interest Earned": ("Total des intérêts gagnés", "مجموع الفوائد المكتسبة"),
    "Final Projected Balance": ("Solde final prévu", "الرصيد النهائي المتوقع"),
    "Target Amount": ("Montant visé", "المبلغ المستهدف"),
    "Current Savings": ("Épargne actuelle", "المدخرات الحالية"),
    "Monthly Deposit": ("Versement mensuel", "الإيداع الشهري"),
    "Annual Return": ("Rendement annuel", "العائد السنوي"),
    "Months to Goal": ("Mois avant l’objectif", "الأشهر حتى بلوغ الهدف"),
    "Goal Reached Date": ("Date d’atteinte de l’objectif", "تاريخ بلوغ الهدف"),
    "Starting Progress": ("Progression de départ", "التقدم عند البداية"),
    # Expense report
    "Expense Report": ("Note de frais", "تقرير المصاريف"),
    "Employee": ("Employé(e)", "الموظف"),
    "Purpose": ("Motif", "الغرض"),
    "Period": ("Période", "الفترة"),
    "Paid By": ("Payé par", "الدافع"),
    "Paid by": ("Payé par", "الدافع"),
    "Billable": ("Remboursable", "قابل للتعويض"),
    "Receipt": ("Justificatif", "الإيصال"),
    "By Category": ("Par catégorie", "حسب الفئة"),
    "Personal = you paid, Company = paid directly.": (
        "Personnel = payé par vous, Entreprise = payé directement.",
        "شخصي = دفعته أنت، الشركة = دفعته الشركة مباشرة.",
    ),
    "Invalid payer": ("Payeur non valide", "دافع غير صالح"),
    "Pick Personal or Company (the totals key on it).": (
        "Choisissez Personnel ou Entreprise (les totaux en dépendent).",
        "اختر شخصي أو الشركة (تعتمد المجاميع على ذلك).",
    ),
    "Yes = reimbursable / client-billable expense.": (
        "Oui = dépense remboursable ou refacturable au client.",
        "نعم = مصروف قابل للتعويض أو يُحمَّل على العميل.",
    ),
    "Pick Yes or No (the reimbursement math keys on it).": (
        "Choisissez Oui ou Non (le remboursement en dépend).",
        "اختر نعم أو لا (يعتمد حساب التعويض على ذلك).",
    ),
    "Do you have the receipt for this expense?": (
        "Avez-vous le justificatif de cette dépense ?",
        "هل لديك إيصال لهذا المصروف؟",
    ),
    "Pick Yes or No.": ("Choisissez Oui ou Non.", "اختر نعم أو لا."),
    "Paid Personally (total)": ("Payé personnellement (total)", "المدفوع شخصيًا (المجموع)"),
    "Paid by Company (total)": ("Payé par l’entreprise (total)", "المدفوع من الشركة (المجموع)"),
    "Reimbursable (paid personally, billable)": (
        "À rembourser (payé personnellement, remboursable)",
        "يستحق التعويض (مدفوع شخصيًا وقابل للتعويض)",
    ),
    "Personal non-billable (not reimbursable)": (
        "Personnel non remboursable",
        "شخصي غير قابل للتعويض",
    ),
    "Company-paid non-billable (owe back)": (
        "Payé par l’entreprise, non remboursable (à rendre)",
        "مدفوع من الشركة وغير قابل للتعويض (يجب رده)",
    ),
    "Net Due to Employee": ("Net dû à l’employé(e)", "الصافي المستحق للموظف"),
    "Reimbursement Summary": ("Résumé du remboursement", "ملخص التعويض"),
    # Price list
    "Price List": ("Liste de prix", "قائمة الأسعار"),
    "SKU": ("Référence", "رمز المنتج"),
    "Product": ("Produit", "المنتج"),
    "Products": ("Produits", "المنتجات"),
    "Cost": ("Coût", "التكلفة"),
    "Net Price": ("Prix HT", "السعر الصافي"),
    "Gross Price": ("Prix TTC", "السعر شامل الضريبة"),
    "Markup %": ("Taux de marge %", "نسبة الزيادة %"),
    "Margin %": ("Taux de marque %", "هامش الربح %"),
    "Avg Margin %": ("Taux de marque moyen %", "متوسط هامش الربح %"),
    "VAT Rate": ("Taux de TVA", "معدل الضريبة"),
    "Total / Average": ("Total / Moyenne", "المجموع / المتوسط"),
    "Total Cost": ("Coût total", "مجموع التكلفة"),
    "Total Price": ("Prix total", "مجموع الأسعار"),
    "Gross Margin by Product": ("Taux de marque par produit", "هامش الربح حسب المنتج"),
    "Category Summary": ("Résumé par catégorie", "ملخص حسب الفئة"),
    # Net worth
    "Assets": ("Actifs", "الأصول"),
    "Total Assets": ("Total des actifs", "مجموع الأصول"),
    "Liabilities": ("Dettes", "الديون"),
    "Total Liabilities": ("Total des dettes", "مجموع الديون"),
    "Net Worth": ("Patrimoine net", "صافي الثروة"),
    "Debt-to-Asset Ratio": ("Taux d’endettement", "نسبة الديون إلى الأصول"),
    "Net Worth Summary": ("Résumé du patrimoine", "ملخص صافي الثروة"),
    "Net Worth Statement": ("État du patrimoine", "بيان صافي الثروة"),
    "Assets vs Liabilities": ("Actifs et dettes", "الأصول والديون"),
    "As of": ("Au", "بتاريخ"),
    "% of Assets": ("% des actifs", "% من الأصول"),
    "% of Liabilities": ("% des dettes", "% من الديون"),
    "Assets by Category": ("Actifs par catégorie", "الأصول حسب الفئة"),
    "Liabilities by Category": ("Dettes par catégorie", "الديون حسب الفئة"),
    "Category Breakdown": ("Répartition par catégorie", "التوزيع حسب الفئة"),
    "No assets provided": ("Aucun actif indiqué", "لم تُذكر أي أصول"),
    "No liabilities provided": ("Aucune dette indiquée", "لم تُذكر أي ديون"),
    # Break-even
    "Units Sold": ("Unités vendues", "الوحدات المبيعة"),
    "Fixed Costs": ("Coûts fixes", "التكاليف الثابتة"),
    "Variable Costs": ("Coûts variables", "التكاليف المتغيرة"),
    "Total Costs": ("Coûts totaux", "مجموع التكاليف"),
    "Revenue": ("Chiffre d’affaires", "الإيرادات"),
    "Profit / (Loss)": ("Bénéfice / (perte)", "الربح / (الخسارة)"),
    "Sensitivity Analysis": ("Analyse de sensibilité", "تحليل الحساسية"),
    "Cost, Revenue & Profit vs Units": (
        "Coûts, chiffre d’affaires et bénéfice par volume",
        "التكاليف والإيرادات والربح حسب الوحدات",
    ),
    "Price per Unit": ("Prix unitaire", "سعر الوحدة"),
    "Variable Cost per Unit": ("Coût variable unitaire", "التكلفة المتغيرة للوحدة"),
    "Target Profit": ("Bénéfice visé", "الربح المستهدف"),
    "Break-Even Results": ("Résultats du seuil de rentabilité", "نتائج نقطة التعادل"),
    "Contribution Margin per Unit": ("Marge sur coût variable unitaire", "هامش المساهمة للوحدة"),
    "Contribution Margin Ratio": ("Taux de marge sur coût variable", "نسبة هامش المساهمة"),
    "Break-Even Units": ("Seuil de rentabilité (unités)", "نقطة التعادل (وحدات)"),
    "Break-Even Revenue": ("Seuil de rentabilité (chiffre d’affaires)", "نقطة التعادل (إيرادات)"),
    "Units for Target Profit": ("Unités pour le bénéfice visé", "الوحدات اللازمة للربح المستهدف"),
    "Revenue for Target Profit": (
        "Chiffre d’affaires pour le bénéfice visé",
        "الإيرادات اللازمة للربح المستهدف",
    ),
    # Cash flow
    "Direction": ("Sens", "الاتجاه"),
    "in = adds cash this month, out = removes it.": (
        "entrée = ajoute de l’argent ce mois-ci, sortie = en retire.",
        "دخول = يضيف نقدًا هذا الشهر، خروج = يخصمه.",
    ),
    "Invalid direction": ("Sens non valide", "اتجاه غير صالح"),
    "Use in or out (the forecast SUMIFS keys on it).": (
        "Utilisez entrée ou sortie (les prévisions en dépendent).",
        "استخدم دخول أو خروج (تعتمد التوقعات على ذلك).",
    ),
    "Monthly Income (repeats every month)": (
        "Revenus mensuels (répétés chaque mois)",
        "الدخل الشهري (يتكرر كل شهر)",
    ),
    "Total Monthly Income": ("Total des revenus mensuels", "مجموع الدخل الشهري"),
    "Monthly Expenses (repeat every month)": (
        "Dépenses mensuelles (répétées chaque mois)",
        "المصاريف الشهرية (تتكرر كل شهر)",
    ),
    "Total Monthly Expenses": ("Total des dépenses mensuelles", "مجموع المصاريف الشهرية"),
    "One-Off Items (specific months only)": (
        "Éléments ponctuels (certains mois seulement)",
        "بنود لمرة واحدة (أشهر محددة فقط)",
    ),
    "Extra In": ("Entrées ponctuelles", "دخول إضافي"),
    "Extra Out": ("Sorties ponctuelles", "خروج إضافي"),
    "Net Cash Flow": ("Flux de trésorerie net", "صافي التدفق النقدي"),
    "Cash Flow by Month": ("Flux de trésorerie par mois", "التدفق النقدي حسب الشهر"),
    "Closing Balance by Month": ("Solde final par mois", "الرصيد الختامي حسب الشهر"),
    "Cash Flow Forecast": ("Prévisions de trésorerie", "توقعات التدفق النقدي"),
    "Start Month": ("Mois de début", "شهر البداية"),
    "Horizon (Months)": ("Durée (mois)", "المدة (بالأشهر)"),
    "Total Income (horizon)": ("Total des revenus (période)", "مجموع الدخل (الفترة)"),
    "Total Expenses (horizon)": ("Total des dépenses (période)", "مجموع المصاريف (الفترة)"),
    "Total One-Off In": ("Total des entrées ponctuelles", "مجموع الدخول الإضافي"),
    "Total One-Off Out": ("Total des sorties ponctuelles", "مجموع الخروج الإضافي"),
    "Net Change": ("Variation nette", "صافي التغير"),
    "Final Closing Balance": ("Solde final de la période", "الرصيد الختامي النهائي"),
    "Lowest Balance": ("Solde le plus bas", "أدنى رصيد"),
    "Negative-Balance Months": ("Mois à solde négatif", "أشهر الرصيد السالب"),
    "Average Monthly Net": ("Flux net mensuel moyen", "متوسط الصافي الشهري"),
    "No monthly income lines provided": ("Aucun revenu mensuel indiqué", "لم يُذكر أي دخل شهري"),
    "No monthly expense lines provided": (
        "Aucune dépense mensuelle indiquée",
        "لم تُذكر أي مصاريف شهرية",
    ),
    "One-off item": ("Élément ponctuel", "بند لمرة واحدة"),
    "Expenses by Category": ("Dépenses par catégorie", "المصاريف حسب الفئة"),
    "Asset Mix": ("Composition des actifs", "توزيع الأصول"),
    "Cost vs Price by Category": ("Coût et prix par catégorie", "التكلفة والسعر حسب الفئة"),
    "Forecast Summary": ("Résumé des prévisions", "ملخص التوقعات"),
}

# Labels with a variable part, as regular expressions over the whole text.
DAYS: Dict[str, Pair] = {
    "Mon": ("Lun", "الإثنين"),
    "Tue": ("Mar", "الثلاثاء"),
    "Wed": ("Mer", "الأربعاء"),
    "Thu": ("Jeu", "الخميس"),
    "Fri": ("Ven", "الجمعة"),
    "Sat": ("Sam", "السبت"),
    "Sun": ("Dim", "الأحد"),
}
MONTHS: Dict[str, Pair] = {
    "January": ("janvier", "يناير"),
    "February": ("février", "فبراير"),
    "March": ("mars", "مارس"),
    "April": ("avril", "أبريل"),
    "June": ("juin", "يونيو"),
    "July": ("juillet", "يوليو"),
    "August": ("août", "أغسطس"),
    "September": ("septembre", "سبتمبر"),
    "October": ("octobre", "أكتوبر"),
    "November": ("novembre", "نوفمبر"),
    "December": ("décembre", "ديسمبر"),
    "Jan": ("janv.", "يناير"),
    "Feb": ("févr.", "فبراير"),
    "Mar": ("mars", "مارس"),
    "Apr": ("avr.", "أبريل"),
    "May": ("mai", "مايو"),
    "Jun": ("juin", "يونيو"),
    "Jul": ("juil.", "يوليو"),
    "Aug": ("août", "أغسطس"),
    "Sep": ("sept.", "سبتمبر"),
    "Oct": ("oct.", "أكتوبر"),
    "Nov": ("nov.", "نوفمبر"),
    "Dec": ("déc.", "ديسمبر"),
}

VARIABLE_LABELS: Tuple[Tuple[str, Pair], ...] = (
    (r"Habit (\d+)", (r"Habitude \1", r"عادة \1")),
    (r"Habit Tracker — (.+) \+ (.+)", (r"Suivi d’habitudes — \1 et \2", r"متابعة العادات — \1 و\2")),
    (r"Completion Rate by Habit — (.+)", (r"Réussite par habitude — \1", r"الإنجاز حسب العادة — \1")),
    (r"Daily Completion Trend — (.+)", (r"Réussite jour par jour — \1", r"الإنجاز يومًا بيوم — \1")),
    (
        r"This file tracks (.+) \+ (.+)\.",
        (r"Ce fichier couvre \1 et \2.", r"يغطي هذا الملف \1 و\2."),
    ),
    (
        r"Week of (\S+) to (\S+) — type dishes into the grid; coverage counts update automatically\.",
        (
            r"Semaine du \1 au \2 : écrivez vos plats dans la grille, les totaux se calculent seuls.",
            r"الأسبوع من \1 إلى \2: اكتب الأطباق في الجدول وتُحسب المجاميع تلقائيًا.",
        ),
    ),
    (
        r"Week of (\S+) — To Buy = Quantity − Have at Home, never below 0\. Update Have at Home as you shop\.",
        (
            r"Semaine du \1. À acheter = quantité − déjà à la maison. Mettez à jour ce que vous avez après vos courses.",
            r"أسبوع \1. للشراء = الكمية − المتوفر في المنزل. حدّث المتوفر بعد التسوق.",
        ),
    ),
    (r"Inventory Tracker — Dashboard", (r"Inventaire — Tableau de bord", r"المخزون — لوحة المتابعة")),
    (r"(.+) — Dashboard", (r"\1 — Tableau de bord", r"\1 — لوحة المتابعة")),
    (r"(.+) — Project Plan", (r"\1 — Plan de projet", r"\1 — خطة المشروع")),
    (
        r"Shift Rota — Week of (.+)",
        (r"Planning des équipes — semaine du \1", r"جدول المناوبات — أسبوع \1"),
    ),
    (
        r"(.+) Shift Rota — Week of (.+)",
        (r"Planning — \1 — semaine du \2", r"جدول المناوبات — \1 — أسبوع \2"),
    ),
    (
        r"Weekly Hours by Staff — Week of (.+)",
        (r"Heures par personne — semaine du \1", r"الساعات لكل موظف — أسبوع \1"),
    ),
    (r"Leave Tracker — (.+)", (r"Suivi des congés — \1", r"متابعة الإجازات — \1")),
    (
        r"Leave Days by Employee — (.+)",
        (r"Jours de congé par employé — \1", r"أيام الإجازة لكل موظف — \1"),
    ),
    (
        r"[A-Z.]+ = raw per-member weights .+",  # The columns depend on the members.
        (
            "À gauche, les parts de chaque membre par dépense (1 = égal) ; à droite, la fraction du montant qui lui revient.",
            "على جهة، حصص كل عضو لكل مصروف (1 = متساوٍ)، وعلى الجهة الأخرى نسبته من المبلغ.",
        ),
    ),
    (r"(.+) — Expense Split", (r"\1 — Dépenses partagées", r"\1 — المصاريف المشتركة")),
    (r"Sales Log — (.+)", (r"Journal des ventes — \1", r"سجل المبيعات — \1")),
    (r"Payroll — (.+)", (r"Paie — \1", r"الرواتب — \1")),
    (
        r"Timesheet — Week of (.+)",
        (r"Feuille d’heures — semaine du \1", r"ساعات العمل — أسبوع \1"),
    ),
    (
        r"Timesheet — (.+) — Week of (.+)",
        (r"Feuille d’heures — \1 — semaine du \2", r"ساعات العمل — \1 — أسبوع \2"),
    ),
    (
        r"Hours by Project — Week of (.+)",
        (r"Heures par projet — semaine du \1", r"الساعات حسب المشروع — أسبوع \1"),
    ),
    (r"ID: (.+)", (r"Identifiant : \1", r"المعرّف: \1")),
    (r"Phone: (.+)", (r"Tél. : \1", r"الهاتف: \1")),
    (r"Email: (.+)", (r"E-mail : \1", r"البريد الإلكتروني: \1")),
    (r"Fax: (.+)", (r"Fax : \1", r"الفاكس: \1")),
    (r"Tax \((.+)%\)", (r"TVA (\1 %)", r"الضريبة (\1%)")),
    (r"Discount \((.+)%\)", (r"Remise (\1 %)", r"الخصم (\1%)")),
    (r"Expense Report — (.+)", (r"Note de frais — \1", r"تقرير المصاريف — \1")),
    (r"(\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)", (r"du \1 au \2", r"من \1 إلى \2")),
    (r"from (\d{4}-\d\d-\d\d)", (r"à partir du \1", r"ابتداءً من \1")),
    (r"to (\d{4}-\d\d-\d\d)", (r"jusqu’au \1", r"حتى \1")),
    (r"(.+) — Savings Goal", (r"\1 — Objectif d’épargne", r"\1 — هدف الادخار")),
    (r"(.+) Growth", (r"Progression : \1", r"التقدم: \1")),
    (
        r"Break-Even Analysis — Product",
        (r"Analyse du seuil de rentabilité", r"تحليل نقطة التعادل"),
    ),
    (
        r"Break-Even Analysis — (.+)",
        (r"Analyse du seuil de rentabilité — \1", r"تحليل نقطة التعادل — \1"),
    ),
    (r"(.+) Cash Flow Forecast", (r"Prévisions de trésorerie — \1", r"توقعات التدفق النقدي — \1")),
    (r"(.+) Budget", (r"Budget — \1", r"الميزانية — \1")),
    (r"(.+) Expenses", (r"Dépenses — \1", r"المصاريف — \1")),
)

# Explanations under the tables, found by their first and last words.
NOTES: Tuple[Tuple[str, str, Pair], ...] = (
    (
        "Mark habits with ✓ (done)",
        "columns are editable.",
        (
            "Marquez vos habitudes avec ✓ (fait) ou x (manqué) ; une cellule vide reste à venir. Le score du jour compte les ✓ des habitudes actives et le pourcentage les divise par leur nombre. La ligne du jour est en jaune. Seules les marques et les notes sont modifiables.",
            "سجّل عاداتك بعلامة ✓ (تم) أو x (لم يتم)، والخلية الفارغة قيد الانتظار. تحسب نتيجة اليوم علامات ✓ للعادات النشطة وتقسمها النسبة على عددها. يظهر صف اليوم بالأصفر. يمكن تعديل العلامات والملاحظات فقط.",
        ),
    ),
    (
        "Every value updates live from the Tracker.",
        "Streaks span the whole tracker.",
        (
            "Tous les chiffres viennent de la feuille Suivi. Taux global = ✓ du mois ÷ (jours écoulés × habitudes actives). Une journée parfaite compte un ✓ pour chaque habitude active. Le classement se fonde sur le mois en cours, les séries sur tout le fichier.",
            "تأتي كل الأرقام من ورقة المتابعة. النسبة الإجمالية = ✓ هذا الشهر ÷ (الأيام المنقضية × العادات النشطة). اليوم الكامل فيه ✓ لكل عادة نشطة. يعتمد الترتيب على الشهر الحالي والسلاسل على الملف كله.",
        ),
    ),
    (
        "Only the Name, Target, Active, Start Date and Color columns",
        "only count active habits.",
        (
            "Seuls le nom, l’objectif, l’activité, la date de début et la couleur sont modifiables. Série en cours : jours ✓ de suite jusqu’à aujourd’hui. Meilleure série : la plus longue du fichier. Taux de réussite = ✓ du mois ÷ jours écoulés. Mettez Non aux lignes inutilisées pour qu’elles ne comptent pas.",
            "يمكن تعديل الاسم والهدف والنشاط وتاريخ البداية واللون فقط. السلسلة الحالية: أيام ✓ متتالية حتى اليوم. أفضل سلسلة: الأطول في الملف. نسبة الإنجاز = ✓ هذا الشهر ÷ الأيام المنقضية. اختر لا للصفوف غير المستعملة حتى لا تُحسب.",
        ),
    ),
    (
        "Hidden calculation sheet. Row 1: active-habit flags",
        "Unhide to inspect or extend them.",
        (
            "Feuille de calcul masquée : elle prépare les séries et les totaux affichés dans les autres feuilles. Si vous ajoutez des jours au suivi, étendez aussi ses colonnes C à L.",
            "ورقة حساب مخفية تُعد السلاسل والمجاميع المعروضة في الأوراق الأخرى. إذا أضفت أيامًا إلى المتابعة فمدّد أعمدتها من C إلى L أيضًا.",
        ),
    ),
    (
        "Type the dish names straight into",
        "what you already have at home.",
        (
            "Écrivez vos plats directement dans la grille. Les repas prévus sont comptés par jour et par type de repas, et une journée complète passe en vert. La liste de courses calcule ce qu’il reste à acheter.",
            "اكتب أطباقك مباشرة في الجدول. تُحسب الوجبات المخططة لكل يوم ولكل نوع، ويظهر اليوم المكتمل بالأخضر. تحسب قائمة التسوق ما بقي للشراء.",
        ),
    ),
    (
        "Grouped by category. Quantity and Have at Home",
        "from the row above.",
        (
            "Les articles sont regroupés par catégorie. À acheter = quantité − déjà à la maison, et reste vide sans quantité. Les lignes en jaune sont encore à acheter. Ajoutez vos articles sur les lignes vides et recopiez la formule de la ligne du dessus.",
            "الأغراض مجمّعة حسب الفئة. للشراء = الكمية − المتوفر في المنزل، ويبقى فارغًا دون كمية. الصفوف الصفراء ما زالت للشراء. أضف أغراضك في الصفوف الفارغة وانسخ الصيغة من الصف الذي فوقها.",
        ),
    ),
    (
        "Every value updates live from the Inventory sheet.",
        "follows the Status column.",
        (
            "Tous les chiffres viennent de la feuille Inventaire. Plus-value = valeur actuelle - valeur d’achat. Stock bas : articles arrivés à leur stock minimum. Garanties : celles qui expirent dans les 60 jours. Ajoutez les nouveaux articles en bas de l’inventaire pour garder la liste des ajouts récents exacte.",
            "تأتي كل الأرقام من ورقة المخزون. الربح غير المحقق = القيمة الحالية - قيمة الشراء. المخزون المنخفض: أغراض بلغت حدها الأدنى. الضمانات: ما ينتهي خلال 60 يومًا. أضف الأغراض الجديدة أسفل المخزون لتبقى قائمة الإضافات الأخيرة صحيحة.",
        ),
    ),
    (
        "Hidden calculation sheet. The helper columns C..J",
        "Unhide to inspect.",
        (
            "Feuille de calcul masquée : elle prépare les classements et les listes du tableau de bord. Si vous ajoutez des lignes à l’inventaire, étendez aussi ses colonnes.",
            "ورقة حساب مخفية تُعد الترتيبات والقوائم للوحة المتابعة. إذا أضفت صفوفًا إلى المخزون فمدّد أعمدتها أيضًا.",
        ),
    ),
    (
        "Type in the white cells",
        "whenever you edit a row.",
        (
            "Remplissez les cellules blanches : le numéro, les valeurs totales et l’ancienneté sont automatiques. La quantité passe en rouge au stock minimum et la garantie en orange à moins de 60 jours. Ajoutez catégories et emplacements dans leurs feuilles. Indiquez la date du jour dans Mise à jour après une modification.",
            "املأ الخلايا البيضاء: الرقم والقيم الإجمالية ومدة الملكية تلقائية. تظهر الكمية بالأحمر عند الحد الأدنى والضمان بالبرتقالي قبل 60 يومًا من انتهائه. أضف الفئات والأماكن في ورقتيهما. اكتب تاريخ اليوم في آخر تحديث عند تعديل صف.",
        ),
    ),
    (
        "Type new categories in column A",
        "whose Category matches.",
        (
            "Ajoutez vos catégories dans la première colonne : elles apparaissent aussitôt dans la liste de l’inventaire. Le nombre d’articles se calcule seul.",
            "أضف فئاتك في العمود الأول فتظهر فورًا في قائمة المخزون. يُحسب عدد الأغراض تلقائيًا.",
        ),
    ),
    (
        "Type new locations in column A",
        "placed here.",
        (
            "Ajoutez vos emplacements dans la première colonne : ils apparaissent aussitôt dans la liste de l’inventaire. Le nombre d’articles se calcule seul.",
            "أضف أماكنك في العمود الأول فتظهر فورًا في قائمة المخزون. يُحسب عدد الأغراض تلقائيًا.",
        ),
    ),
    (
        "One event per workbook.",
        "figures recalculate live.",
        (
            "Un événement par fichier. Les feuilles Invités, Prestataires et Tâches sont à remplir (des lignes vides sont prêtes) ; le compte à rebours et les chiffres de cette page se mettent à jour.",
            "مناسبة واحدة لكل ملف. املأ أوراق المدعوين ومقدمي الخدمات والمهام (توجد صفوف فارغة جاهزة)، وتتحدث أرقام هذه الصفحة والعد التنازلي تلقائيًا.",
        ),
    ),
    (
        "Balance Due = Cost - Deposit Paid",
        "against the event budget.",
        (
            "Reste à payer = coût - acompte versé. Un prestataire annulé ne doit plus être payé et seul son acompte compte dans le coût total. Le budget et le graphique comparent les totaux au budget de l’événement.",
            "المتبقي = التكلفة - العربون المدفوع. مقدم الخدمة الملغى لا يستحق شيئًا آخر، ويُحسب عربونه فقط في التكلفة الإجمالية. تقارن الميزانية والرسم البياني المجاميع بميزانية المناسبة.",
        ),
    ),
    (
        "Pick a shift code for each staff member and day",
        "Off days tint amber.",
        (
            "Choisissez un code pour chaque personne et chaque jour ; la liste vient de la feuille Codes. Les heures de la semaine se calculent seules et la dernière ligne donne le total par jour. Un jour vide compte 0 heure. Au-delà de 40 heures, la semaine passe en orange, au-delà de 48 en rouge.",
            "اختر رمزًا لكل موظف ولكل يوم؛ تأتي القائمة من ورقة الرموز. تُحسب ساعات الأسبوع تلقائيًا ويعرض الصف الأخير مجموع كل يوم. اليوم الفارغ يُحسب 0 ساعة. يظهر الأسبوع بالبرتقالي فوق 40 ساعة وبالأحمر فوق 48.",
        ),
    ),
    (
        "One row per shift code.",
        "(via the hidden Calc sheet).",
        (
            "Une ligne par code. Le code apparaît dans les listes du planning ; les heures sont celles comptées pour ce code. Modifiez-les ici et tous les totaux sont recalculés.",
            "صف لكل رمز. يظهر الرمز في قوائم الجدول، والساعات هي ما يُحسب لهذا الرمز. عدّلها هنا لتُحسب كل المجاميع من جديد.",
        ),
    ),
    (
        "Hidden calculation sheet. Day columns C..I",
        "Unhide to inspect.",
        (
            "Feuille de calcul masquée : elle remplace chaque code par ses heures et additionne la semaine de chaque personne.",
            "ورقة حساب مخفية: تحوّل كل رمز إلى ساعاته وتجمع أسبوع كل موظف.",
        ),
    ),
    (
        "Type people into the Employee column",
        "amber when five days or fewer are left.",
        (
            "Saisissez les personnes dans la colonne Employé(e) : les calculs se remplissent seuls. Les droits et les jours reportés sont à saisir. Restant = droits + reportés - réservés. Ajoutez les congés dans la feuille Congés. Le restant passe en rouge en cas de dépassement et en orange à partir de cinq jours.",
            "أدخل الأشخاص في عمود الموظف: تُملأ الحسابات تلقائيًا. الرصيد السنوي والأيام المرحّلة قابلة للتعديل. المتبقي = الرصيد + المرحّلة - المحجوزة. أضف الإجازات في ورقة الإجازات. يظهر المتبقي بالأحمر عند تجاوز الرصيد وبالبرتقالي عند بقاء خمسة أيام أو أقل.",
        ),
    ),
    (
        "Duration = End − Start + 1 (inclusive calendar days) and stays blank",
        "Taken vs Planned per employee.",
        (
            "Durée = fin - début + 1, en jours calendaires, premier et dernier jours compris. Un congé annulé compte 0 jour. Les noms viennent de la feuille Soldes, le type et le statut des listes déroulantes.",
            "المدة = النهاية - البداية + 1 بالأيام التقويمية، مع احتساب اليوم الأول والأخير. الإجازة الملغاة تُحسب 0. تأتي الأسماء من ورقة الأرصدة، والنوع والحالة من القوائم المنسدلة.",
        ),
    ),
    (
        "One row per shared cost.",
        "live balances on the Summary sheet.",
        (
            "Une ligne par dépense commune. Le payeur se choisit dans la liste des membres de la feuille Résumé. La colonne Parts indique les parts inégales de la demande, sinon « égal ». Les soldes sont recalculés dans la feuille Résumé.",
            "صف لكل مصروف مشترك. يُختار الدافع من قائمة الأعضاء في ورقة الملخص. يبين عمود الحصص الحصص غير المتساوية المذكورة في الطلب. تُحسب الأرصدة في ورقة الملخص.",
        ),
    ),
    (
        "Paid = SUMIF over the expenses by payer.",
        "The Total row proves the balances sum to zero.",
        (
            "Payé = total des dépenses réglées par la personne. Part due = sa part du total. Solde = payé - part due : positif, elle doit recevoir de l’argent ; négatif, elle en doit. Le total des soldes est toujours zéro.",
            "المدفوع = مجموع ما دفعه الشخص. الحصة المستحقة = نصيبه من المجموع. الرصيد = المدفوع - الحصة: الموجب يعني أن له مالًا، والسالب يعني أن عليه مالًا. مجموع الأرصدة دائمًا صفر.",
        ),
    ),
    (
        "Settlement suggestions: the fewest",
        "after editing expenses.",
        (
            "Remboursements proposés : le moins de virements possible pour tout solder. Ils sont calculés à la création du fichier ; vérifiez-les après une modification des dépenses.",
            "التسويات المقترحة: أقل عدد من التحويلات لتسوية الجميع. حُسبت عند إنشاء الملف، فراجعها بعد تعديل المصاريف.",
        ),
    ),
    (
        "Hidden calculation sheet for the unequal split.",
        "Unhide to inspect.",
        (
            "Feuille de calcul masquée pour les parts inégales. Modifiez une part et tous les soldes sont recalculés.",
            "ورقة حساب مخفية للحصص غير المتساوية. عدّل حصة لتُحسب كل الأرصدة من جديد.",
        ),
    ),
    (
        "Variance = Actual - Target.",
        "counts as good for that KPI.",
        (
            "Écart = réel - objectif. L’atteinte compare le réel à l’objectif, ou l’inverse quand une valeur basse est meilleure (coûts, délais). Statut : atteint à partir de 100 %, à surveiller à partir de 90 %, sinon non atteint. Les indicateurs sont regroupés par unité.",
            "الفرق = الفعلي - الهدف. تقارن نسبة التحقيق الفعلي بالهدف، أو العكس عندما تكون القيمة الأقل أفضل (التكاليف، المدد). الحالة: محقق من 100%، تحت المراقبة من 90%، وإلا غير محقق. المؤشرات مجمعة حسب الوحدة.",
        ),
    ),
    (
        "Blank pipeline template",
        "pick a stage for every deal.",
        (
            "Saisissez vos affaires dans les lignes vides et choisissez une étape pour chacune : une affaire sans étape n’est comptée dans aucune ligne du résumé.",
            "أدخل صفقاتك في الصفوف الفارغة واختر مرحلة لكل صفقة: الصفقة بدون مرحلة لا تُحسب في الملخص.",
        ),
    ),
    (
        "Weighted Value = Value x Probability",
        "stages red.",
        (
            "Valeur pondérée = valeur × probabilité, ou la valeur seule sans probabilité. Une affaire gagnée compte en entier, une affaire perdue compte 0. Les jours restants négatifs et les clôtures dépassées sont en rouge. La liste des étapes se modifie dans la feuille Étapes.",
            "القيمة المرجحة = القيمة × الاحتمال، أو القيمة وحدها دون احتمال. الصفقة الرابحة تُحسب كاملة والخاسرة تُحسب 0. تظهر الأيام السالبة ومواعيد الإغلاق الفائتة بالأحمر. يمكن تعديل قائمة المراحل في ورقة المراحل.",
        ),
    ),
    (
        "Deal counts are COUNTIF",
        "(live TODAY() comparison).",
        (
            "Les nombres et les montants sont calculés à partir de la feuille Affaires, selon les étapes de la colonne A. La valeur des affaires en cours exclut les affaires gagnées et perdues. Ajoutez une ligne ici pour ajouter une étape à la liste déroulante.",
            "تُحسب الأعداد والمبالغ من ورقة الصفقات حسب المراحل في العمود A. لا تشمل قيمة الصفقات المفتوحة الصفقات الرابحة والخاسرة. أضف صفًا هنا لإضافة مرحلة إلى القائمة المنسدلة.",
        ),
    ),
    (
        "Blank tracker template",
        "until invoices are logged).",
        (
            "Saisissez vos factures dans les lignes vides : le reste dû, les jours de retard et le statut sont calculés à partir de la date en B2. La feuille Résumé présente les retards par tranche.",
            "أدخل فواتيرك في الصفوف الفارغة: يُحسب المبلغ المتبقي وأيام التأخير والحالة حسب التاريخ في B2. تعرض ورقة الملخص المبالغ حسب مدة التأخير.",
        ),
    ),
    (
        "Outstanding = Amount - Paid.",
        "and per-customer rollups.",
        (
            "Reste dû = montant - payé. Les jours de retard et le statut sont calculés à partir de la date en B2 : remplacez-la pour figer une date. La feuille Résumé présente les retards par tranche et par client.",
            "المبلغ المتبقي = المبلغ - المدفوع. تُحسب أيام التأخير والحالة حسب التاريخ في B2: غيّره لتثبيت تاريخ معيّن. تعرض ورقة الملخص المبالغ حسب مدة التأخير وحسب العميل.",
        ),
    ),
    (
        "Aging buckets count",
        "on the Receivables sheet.",
        (
            "Les tranches regroupent le reste dû de la feuille Créances selon les jours de retard. Elles restent à 0 tant qu’aucune facture n’est saisie.",
            "تجمع الفترات المبالغ المتبقية في ورقة المستحقات حسب أيام التأخير، وتبقى 0 حتى تُسجَّل الفواتير.",
        ),
    ),
    (
        "Aging buckets count",
        "when the tracker changes.",
        (
            "Les tranches regroupent le reste dû de la feuille Créances selon les jours de retard. Tout est mis à jour avec cette feuille.",
            "تجمع الفترات المبالغ المتبقية في ورقة المستحقات حسب أيام التأخير، ويُحدَّث كل شيء مع تلك الورقة.",
        ),
    ),
    (
        "Blank task plan — one row",
        "update live from there.",
        (
            "Une ligne par tâche. Durée = fin - début + 1. Terminé est en vert, en cours en orange et en retard en rouge.",
            "صف لكل مهمة. المدة = النهاية - البداية + 1. المكتمل بالأخضر، وقيد التنفيذ بالبرتقالي، والمتأخر بالأحمر.",
        ),
    ),
    (
        "One row per task.",
        "update as you edit.",
        (
            "Une ligne par tâche. Durée = fin - début + 1. Terminé est en vert, en cours en orange et en retard en rouge.",
            "صف لكل مهمة. المدة = النهاية - البداية + 1. المكتمل بالأخضر، وقيد التنفيذ بالبرتقالي، والمتأخر بالأحمر.",
        ),
    ),
    (
        "Blank sales-log template",
        "inside the logged range.",
        (
            "Saisissez vos ventes dans les lignes vides. Chiffre d’affaires = quantité x prix unitaire. Le bénéfice et la marge apparaissent dès qu’un coût unitaire est saisi ; un bénéfice négatif est en rouge.",
            "أدخل مبيعاتك في الصفوف الفارغة. الإيرادات = الكمية x سعر الوحدة. يظهر الربح والهامش عند إدخال تكلفة الوحدة، ويظهر الربح السالب بالأحمر.",
        ),
    ),
    (
        "Revenue = Quantity x Unit Price.",
        "inside the logged range.",
        (
            "Chiffre d’affaires = quantité x prix unitaire. Le bénéfice et la marge apparaissent dès qu’un coût unitaire est saisi ; un bénéfice négatif est en rouge.",
            "الإيرادات = الكمية x سعر الوحدة. يظهر الربح والهامش عند إدخال تكلفة الوحدة، ويظهر الربح السالب بالأحمر.",
        ),
    ),
    (
        "Blank-template mode: the topline",
        "charts are generated.",
        (
            "Les totaux restent à 0 tant qu’aucune vente n’est saisie. Écrivez les noms des produits dans le tableau pour voir leur chiffre d’affaires.",
            "تبقى المجاميع 0 حتى تُسجَّل المبيعات. اكتب أسماء المنتجات في الجدول لعرض إيراداتها.",
        ),
    ),
    (
        "Every breakdown is a live SUMIF",
        "only the categorized sales.",
        (
            "Les tableaux et graphiques suivent les lignes de la feuille Ventes. Une vente sans canal ou sans date n’est pas comptée dans le tableau correspondant.",
            "تتبع الجداول والرسوم صفوف ورقة المبيعات. لا تُحسب المبيعات بلا قناة أو بلا تاريخ في الجدول المقابل.",
        ),
    ),
    (
        "Blank payroll template",
        "Hourly/Monthly dropdown.",
        (
            "Saisissez les employés dans les lignes vides. Salaire brut = taux x heures + heures supplémentaires x taux x majoration. Pour un salaire mensuel, le taux est le salaire brut. Impôt = brut x taux d’impôt. Net = brut - impôt - retenues.",
            "أدخل الموظفين في الصفوف الفارغة. الأجر الإجمالي = الأجر x الساعات + الساعات الإضافية x الأجر x المعامل. للراتب الشهري، الأجر هو الراتب الإجمالي. الضريبة = الإجمالي x نسبة الضريبة. الصافي = الإجمالي - الضريبة - الاقتطاعات.",
        ),
    ),
    (
        "Gross Pay = Rate x Hours",
        "Hourly/Monthly dropdown.",
        (
            "Salaire brut = taux x heures + heures supplémentaires x taux x majoration. Pour un salaire mensuel, le taux est le salaire brut. Impôt = brut x taux d’impôt. Net = brut - impôt - retenues.",
            "الأجر الإجمالي = الأجر x الساعات + الساعات الإضافية x الأجر x المعامل. للراتب الشهري، الأجر هو الراتب الإجمالي. الضريبة = الإجمالي x نسبة الضريبة. الصافي = الإجمالي - الضريبة - الاقتطاعات.",
        ),
    ),
    (
        "Type the hours you worked",
        "over 12 red.",
        (
            "Saisissez les heures de chaque jour (vide = jour non travaillé). Les totaux et "
            "le graphique sont mis à jour. Avec un taux horaire, vous pouvez modifier les "
            "hypothèses : taux, seuil des heures supplémentaires (40 heures par semaine par "
            "défaut) et majoration (1,5 par défaut). Les jours de plus de 8 heures sont en "
            "orange, ceux de plus de 12 heures en rouge.",
            "أدخل ساعات كل يوم (فارغ = يوم بلا عمل). تُحدَّث المجاميع والرسم البياني تلقائيًا. "
            "عند وجود أجر للساعة يمكنك تعديل الافتراضات: الأجر، وحد الساعات الإضافية "
            "(40 ساعة في الأسبوع افتراضيًا)، والمعامل (1.5 افتراضيًا). تظهر الأيام التي "
            "تتجاوز 8 ساعات بالبرتقالي، والتي تتجاوز 12 ساعة بالأحمر.",
        ),
    ),
    (
        "Template-built subscription tracker",
        "follow TODAY().",
        (
            "Saisissez vos abonnements dans les lignes vides, puis choisissez la périodicité "
            "et le statut dans les listes. Les équivalents, les totaux des abonnements actifs "
            "et les jours restants sont calculés automatiquement.",
            "أدخل اشتراكاتك في الصفوف الفارغة، ثم اختر الدورية والحالة من القوائم. تُحسب "
            "المبالغ المعادلة ومجاميع الاشتراكات النشطة والأيام المتبقية تلقائيًا.",
        ),
    ),
    (
        "Template-built budget",
        "to plan scenarios.",
        (
            "Les totaux et le résumé sont des formules. Modifiez un montant pour "
            "tester un scénario.",
            "المجاميع والملخص صيغ تُحسب تلقائيًا. غيّر أي مبلغ لتجربة سيناريو آخر.",
        ),
    ),
    (
        "Edit B2 (loan)",
        "previous balance - principal.",
        (
            "Modifiez B2 (prêt), B3 (taux) ou B4 (durée) et tout est recalculé : "
            "mensualité = -PMT(taux/12, durée, prêt), intérêts = solde précédent x "
            "taux/12, capital = mensualité - intérêts, solde = solde précédent - capital.",
            "غيّر B2 (القرض) أو B3 (المعدل) أو B4 (المدة) ليُعاد حساب كل شيء: "
            "القسط = -PMT(المعدل/12, المدة, القرض)، الفائدة = الرصيد السابق x المعدل/12، "
            "أصل القرض = القسط - الفائدة، الرصيد = الرصيد السابق - أصل القرض.",
        ),
    ),
    (
        "All values reference the Amortization",
        "this summary updates.",
        (
            "Toutes les valeurs viennent de la feuille Amortissement : modifiez-y les "
            "données et ce résumé est mis à jour.",
            "كل القيم مأخوذة من ورقة السداد: غيّر البيانات هناك ليُحدَّث هذا الملخص.",
        ),
    ),
    (
        "Edit B2 (target)",
        "land at month end.",
        (
            "Modifiez B2 (objectif), B3 (épargne actuelle), B4 (versement mensuel), B5 "
            "(rendement annuel) ou B6 (date de début) et toute la projection est "
            "recalculée : solde initial = solde final précédent, intérêts = solde "
            "initial x rendement annuel / 12, solde final = solde initial + versement + "
            "intérêts. Les versements sont supposés faits en fin de mois.",
            "غيّر B2 (الهدف) أو B3 (المدخرات الحالية) أو B4 (الإيداع الشهري) أو B5 "
            "(العائد السنوي) أو B6 (تاريخ البداية) ليُعاد حساب التوقع كاملًا: الرصيد "
            "الافتتاحي = الرصيد الختامي السابق، الفائدة = الرصيد الافتتاحي x العائد "
            "السنوي / 12، الرصيد الختامي = الرصيد الافتتاحي + الإيداع + الفائدة. "
            "يُفترض أن الإيداع يتم في نهاية الشهر.",
        ),
    ),
    (
        "Template-built expense report",
        "red when you owe it.",
        (
            "Remplissez les lignes (date, catégorie, description, montant) et choisissez "
            "Payé par, Remboursable et Justificatif dans les listes : les totaux et le "
            "résumé sont recalculés. À rembourser = payé personnellement ET remboursable. "
            "La case Net dû est verte quand l’entreprise vous doit de l’argent et rouge "
            "quand vous lui en devez.",
            "املأ الأسطر (التاريخ والفئة والوصف والمبلغ) واختر الدافع وقابلية التعويض "
            "والإيصال من القوائم ليُعاد حساب المجاميع والملخص. يستحق التعويض ما دُفع "
            "شخصيًا وكان قابلًا للتعويض. تظهر خانة الصافي بالأخضر عندما تدين لك الشركة "
            "وبالأحمر عندما تدين لها.",
        ),
    ),
    (
        "Blank pricing template",
        "compute themselves.",
        (
            "Modèle vide : saisissez vos produits et les formules se calculent.",
            "نموذج فارغ: أدخل منتجاتك وستُحسب الصيغ تلقائيًا.",
        ),
    ),
    (
        "Markup % =",
        "instead of an error.",
        (
            "Taux de marge = (prix HT - coût) / coût et taux de marque = (prix HT - coût) "
            '/ prix HT ; un coût ou un prix manquant affiche "n/a".',
            "نسبة الزيادة = (السعر الصافي - التكلفة) / التكلفة، وهامش الربح = (السعر "
            'الصافي - التكلفة) / السعر الصافي؛ إذا غاب أحدهما يظهر "n/a".',
        ),
    ),
    (
        "Gross Price = Net Price",
        "gross price reprices.",
        (
            "Prix TTC = prix HT x (1 + taux de TVA) ; modifiez le taux en B2 et tous les "
            "prix TTC changent.",
            "السعر شامل الضريبة = السعر الصافي x (1 + معدل الضريبة)؛ غيّر المعدل في B2 "
            "لتتغير كل الأسعار.",
        ),
    ),
    (
        "The total row sums",
        "formulas over this table.",
        (
            "La ligne de total additionne les montants et fait la moyenne des taux (moins "
            "de 20 % en orange, négatif en rouge). Les catégories viennent de la feuille "
            "Catégories, qui calcule un sous-total pour chacune.",
            "يجمع سطر المجموع المبالغ ويحسب متوسط النسب (أقل من 20% بالبرتقالي والسالب "
            "بالأحمر). تأتي الفئات من ورقة الفئات التي تحسب مجموعًا لكل فئة.",
        ),
    ),
    (
        "Every value is a live COUNTIF",
        "are yours to define).",
        (
            "Les valeurs sont calculées à partir de la feuille Tarifs. Saisissez vos "
            "catégories dans la colonne A : elles alimentent la liste déroulante de la "
            "feuille Tarifs et les sous-totaux.",
            "تُحسب القيم من ورقة الأسعار. أدخل فئاتك في العمود A لتظهر في القائمة "
            "المنسدلة بورقة الأسعار وفي المجاميع.",
        ),
    ),
    (
        "Every value is a live COUNTIF",
        "Pricing category column.",
        (
            "Les valeurs sont calculées à partir de la feuille Tarifs. La colonne A "
            "alimente la liste déroulante des catégories de la feuille Tarifs.",
            "تُحسب القيم من ورقة الأسعار. يغذي العمود A قائمة الفئات المنسدلة في ورقة الأسعار.",
        ),
    ),
    (
        "Live rollups:",
        "guards a zero total.",
        (
            "Chaque total est calculé à partir de la feuille Patrimoine : changez la "
            "catégorie d’un élément et ces tableaux et graphiques sont mis à jour.",
            "يُحسب كل مجموع من ورقة صافي الثروة: غيّر فئة أي بند لتُحدَّث هذه الجداول والرسوم.",
        ),
    ),
    (
        "Edit any value or category",
        "the Breakdown sheet's lists.",
        (
            "Modifiez une valeur ou une catégorie et les totaux, le patrimoine net et la "
            "feuille Répartition sont recalculés. Patrimoine net = total des actifs - "
            "total des dettes ; le taux d’endettement est la part des dettes dans les "
            "actifs. Les listes de catégories viennent de la feuille Répartition.",
            "غيّر أي قيمة أو فئة ليُعاد حساب المجاميع وصافي الثروة وورقة التوزيع. صافي "
            "الثروة = مجموع الأصول - مجموع الديون، ونسبة الديون هي حصة الديون من الأصول. "
            "تأتي قوائم الفئات من ورقة التوزيع.",
        ),
    ),
    (
        "Edit B2 (fixed costs)",
        "below the variable cost.",
        (
            "Modifiez B2 (coûts fixes), B3 (prix), B4 (coût variable) ou B5 (bénéfice "
            "visé) et tous les résultats sont recalculés. Seuil de rentabilité = coûts "
            "fixes / (prix - coût variable), à arrondir à l’unité supérieure. Le bénéfice "
            "devient vert quand le chiffre d’affaires couvre les coûts. Les cases "
            "affichent n/a si le prix ne dépasse pas le coût variable.",
            "غيّر B2 (التكاليف الثابتة) أو B3 (السعر) أو B4 (التكلفة المتغيرة) أو B5 "
            "(الربح المستهدف) ليُعاد حساب كل النتائج. نقطة التعادل = التكاليف الثابتة / "
            "(السعر - التكلفة المتغيرة)، وتُقرَّب إلى الوحدة الأعلى. يظهر الربح بالأخضر "
            "عندما تغطي الإيرادات التكاليف. تظهر n/a إذا لم يتجاوز السعر التكلفة "
            "المتغيرة.",
        ),
    ),
    (
        "All values reference the Forecast",
        "this summary updates.",
        (
            "Toutes les valeurs viennent de la feuille Prévisions : modifiez-y les données "
            "et ce résumé est mis à jour.",
            "كل القيم مأخوذة من ورقة التوقعات: غيّر البيانات هناك ليُحدَّث هذا الملخص.",
        ),
    ),
    (
        "Template-built forecast",
        "previous closing balance.",
        (
            "Modifiez B3 (solde initial), B4 (mois de début) ou B5 (durée) et tout le "
            "tableau est recalculé. Les revenus et dépenses se répètent chaque mois, les "
            "éléments ponctuels comptent pour leur mois et leur sens, et chaque solde "
            "initial reprend le solde final précédent.",
            "غيّر B3 (الرصيد الافتتاحي) أو B4 (شهر البداية) أو B5 (المدة) ليُعاد حساب "
            "الجدول كاملًا. يتكرر الدخل والمصاريف كل شهر، وتُحسب البنود الإضافية في شهرها "
            "وحسب اتجاهها، ويساوي كل رصيد افتتاحي الرصيد الختامي السابق.",
        ),
    ),
)

FILENAMES: Dict[str, str] = {  # French only: Arabic keeps the English file names.
    "inventory_tracker.xlsx": "inventaire.xlsx",
    "shift_schedule.xlsx": "planning_des_equipes.xlsx",
    "kpi_report.xlsx": "indicateurs.xlsx",
    "crm_pipeline.xlsx": "pipeline_commercial.xlsx",
    "receivables.xlsx": "creances.xlsx",
    "project_plan.xlsx": "plan_de_projet.xlsx",
    "sales_tracker.xlsx": "suivi_des_ventes.xlsx",
    "payroll.xlsx": "paie.xlsx",
    "subscription_tracker.xlsx": "suivi_des_abonnements.xlsx",
    "timesheet.xlsx": "feuille_d_heures.xlsx",
    "annual_budget.xlsx": "budget_annuel.xlsx",
    "break_even.xlsx": "seuil_de_rentabilite.xlsx",
    "cashflow_forecast.xlsx": "previsions_de_tresorerie.xlsx",
    "expense_report.xlsx": "note_de_frais.xlsx",
    "invoice.xlsx": "facture.xlsx",
    "loan_amortization_schedule.xlsx": "tableau_d_amortissement.xlsx",
    "monthly_budget.xlsx": "budget_mensuel.xlsx",
    "net_worth.xlsx": "patrimoine.xlsx",
    "price_list.xlsx": "liste_de_prix.xlsx",
    "savings_goal.xlsx": "objectif_d_epargne.xlsx",
    "weekly_budget.xlsx": "budget_hebdomadaire.xlsx",
}
