"""Corpus d'entraînement du classifieur de goûts (A2) : phrases écrites à la main et annotées.

Chaque ligne : « étiquettes séparées par des virgules | phrase ». Une ligne sans étiquette est un contre-exemple.
Aucune donnée d'utilisateur réel n'est utilisée.
"""

ENTRAINEMENT = """
restaurants | j'aime bien manger au restaurant
restaurants | un bon restaurant de poisson
restaurants | je cherche un endroit pour dîner
restaurants | découvrir la cuisine tunisienne, couscous et brik
restaurants | je suis gourmand et j'adore la gastronomie
restaurants | déjeuner dans une bonne table
restaurants | manger des fruits de mer
restaurants | goûter des plats traditionnels
restaurants | I love good food and restaurants
restaurants | a nice place to have dinner
restaurants | une adresse pour un repas le soir
restaurants | pizza, pâtes et grillades
cafes | boire un café tranquillement
cafes | j'adore les cafés
cafes | un salon de thé
cafes | prendre un thé à la menthe aux pignons
cafes | un bon cappuccino et une pâtisserie
cafes | travailler dans un coffee shop
cafes | fumer une chicha au café
cafes | I like coffee and tea
cafes | un petit déjeuner dans un café
cafes | prendre un jus ou un café en terrasse
culture | je suis passionné d'histoire
culture | visiter des musées
culture | les ruines romaines et les sites archéologiques
culture | découvrir le patrimoine et les monuments
culture | j'aime l'art et les expositions
culture | les vieilles mosquées et les palais
culture | visites culturelles
culture | I enjoy museums and history
culture | ancient ruins and heritage sites
culture | apprendre l'histoire de Carthage
culture | l'architecture ancienne me fascine
rooftops | prendre un verre sur un rooftop
rooftops | un toit-terrasse avec vue sur la ville
rooftops | un bar en hauteur
rooftops | j'adore les rooftops
rooftops | boire un cocktail au coucher du soleil sur un toit
rooftops | a rooftop bar with a view
rooftops | une soirée sur les toits
activites | faire du sport en plein air
activites | des activités et des loisirs
activites | une randonnée ou une balade à vélo
activites | du karting, du bowling ou un escape game
activites | des sports nautiques, jet ski et kayak
activites | se promener dans un parc
activites | I want fun activities and outdoor sports
activites | j'aime bouger et faire des choses
activites | balade nature en forêt
wifi | il me faut une bonne connexion internet
wifi | un endroit avec wifi
wifi | je travaille à distance avec mon ordinateur
wifi | pouvoir étudier avec mon laptop
wifi | je suis nomade numérique
wifi | free wifi to work
wifi | réviser mes cours avec internet
terrasse | manger en terrasse
terrasse | être assis dehors au soleil
terrasse | une belle terrasse
terrasse | j'aime les espaces extérieurs et les jardins
terrasse | un patio ombragé
terrasse | sitting outside on a terrace
terrasse | profiter du grand air à table
parking | je viens en voiture
parking | un endroit où se garer facilement
parking | avec un parking
parking | je me déplace en voiture et il faut une place de stationnement
parking | easy parking
parking | stationner sans problème
acces_pmr | je suis en fauteuil roulant
acces_pmr | accessible aux personnes handicapées
acces_pmr | ma mère a du mal à marcher, il faut un accès facile
acces_pmr | accès pmr et rampe
acces_pmr | mobilité réduite
acces_pmr | wheelchair accessible
acces_pmr | un lieu de plain-pied, les escaliers sont impossibles
vue_mer | avec vue sur la mer
vue_mer | au bord de la mer
vue_mer | près de la plage
vue_mer | les pieds dans le sable
vue_mer | regarder les vagues
vue_mer | j'aime la mer
vue_mer | un panorama sur la méditerranée
vue_mer | sea view please
vue_mer | close to the beach
vue_mer | face à la baie
climatisation | un endroit climatisé
climatisation | je supporte mal la chaleur
climatisation | il faut la clim en été
climatisation | air conditioning
climatisation | au frais quand il fait chaud
romantique | un dîner en amoureux
romantique | une soirée romantique
romantique | avec ma femme pour notre anniversaire de mariage
romantique | un rendez-vous avec ma copine
romantique | sortir en couple
romantique | un cadre intime aux chandelles
romantique | a romantic date
romantique | avec mon mari ou mon fiancé
romantique | pour la saint-valentin
famille | je sors avec mes enfants
famille | une sortie en famille
famille | un lieu adapté aux petits
famille | avec mes parents et mes cousins
famille | nous avons un bébé
famille | family friendly with kids
famille | où les enfants peuvent jouer
famille | un dimanche avec mes deux filles
amis | sortir avec mes amis
amis | une soirée entre copains
amis | en groupe avec des potes
amis | retrouver ma bande
amis | hanging out with friends
amis | une sortie entre collègues
amis | un endroit convivial pour un groupe
halal | je mange halal
halal | de la viande halal
halal | halal food only
halal | un établissement halal, c'est important pour moi
halal | nourriture halal obligatoire
vegetarien | je suis végétarien
vegetarien | je suis végane
vegetarien | des plats à base de légumes
vegetarien | options végétariennes
vegetarien | je mange seulement des légumes
vegetarien | vegetarian or vegan options
vegetarien | une alimentation végétale
calme | un endroit calme
calme | j'aime la tranquillité
calme | un lieu paisible et reposant
calme | loin du bruit
calme | pour me détendre et lire un livre
calme | a quiet and peaceful place
calme | peu de monde
calme | au calme pour se reposer
calme | le silence
anime | un endroit animé
anime | de la musique et de l'ambiance
anime | faire la fête
anime | danser toute la nuit
anime | la vie nocturne
anime | du bruit
anime | la foule
anime | beaucoup de monde
anime | a lively place with music
anime | nightlife and parties
anime | les endroits bruyants
anime | des soirées avec un dj
abordable | un endroit abordable
abordable | je suis étudiant avec un petit budget
abordable | des prix raisonnables
abordable | un bon rapport qualité prix
abordable | à petit prix
abordable | economique
abordable | cheap places
abordable | low budget
abordable | je fais attention à mes dépenses
abordable | des bons plans
haut_de_gamme | un restaurant chic
haut_de_gamme | des endroits luxueux
haut_de_gamme | un lieu haut de gamme
haut_de_gamme | une adresse prestigieuse et élégante
haut_de_gamme | les endroits chers
haut_de_gamme | gastronomique étoilé
haut_de_gamme | luxury fine dining
haut_de_gamme | un service raffiné
haut_de_gamme | dépenser beaucoup
haut_de_gamme | trop cher
authentique | un lieu authentique
authentique | là où vont les gens du quartier
authentique | hors des sentiers battus
authentique | une adresse méconnue des touristes
authentique | traditionnel et typique
authentique | a hidden gem
authentique | local and authentic places
authentique | des pépites locales
authentique | l'ambiance des souks et de la médina
cafes,calme | un café calme
cafes,vue_mer | un café avec vue sur la mer
cafes,wifi | un café avec wifi pour travailler
cafes,amis | prendre un café avec mes amies
restaurants,romantique | un restaurant romantique
restaurants,vue_mer | un restaurant de poisson en bord de mer
restaurants,halal | un restaurant halal
restaurants,vegetarien | un restaurant végétarien
restaurants,abordable | manger pour un petit prix
restaurants,haut_de_gamme | un grand restaurant gastronomique et luxueux
restaurants,famille | déjeuner en famille au restaurant
restaurants,authentique | de la cuisine tunisienne authentique et traditionnelle
restaurants,terrasse | dîner en terrasse
rooftops,anime | un rooftop avec de la musique et un dj
rooftops,amis | un verre sur un rooftop entre amis
culture,famille | visiter un musée avec les enfants
culture,authentique | flâner dans la médina et ses monuments
activites,famille | des activités pour les enfants
activites,amis | faire du sport avec des amis
activites,vue_mer | nager et faire du kayak à la plage
calme,vue_mer | une plage tranquille
romantique,vue_mer | un coucher de soleil en amoureux face à la mer
anime,amis | faire la fête avec mes potes
 | bonjour
 | je m'appelle Sami
 | j'ai vingt-cinq ans
 | j'habite à Tunis depuis longtemps
 | merci beaucoup
 | je ne sais pas quoi dire
 | hello my name is Emma
 | je viens de créer mon compte
 | je suis ingénieur
 | on verra bien
 | j'arrive la semaine prochaine
 | test
 | mon chat s'appelle Minou
 | je suis en vacances
 | mon budget est limité à ce montant
 | pour une personne
cafes | où trouver un bon espresso
cafes,terrasse | un café avec une terrasse
restaurants | je veux goûter un bon couscous
restaurants,famille | un restaurant où emmener les enfants
romantique | une sortie avec ma chérie
romantique,vue_mer | une promenade romantique au bord de l'eau
culture | j'adore les sites archéologiques
culture | old palaces and art
rooftops | une terrasse sur le toit pour l'apéro
activites | j'ai envie de faire du kayak
activites | une randonnée dimanche
wifi | je télétravaille souvent
wifi | un lieu avec une connexion internet rapide
terrasse | manger à l'extérieur
parking | il me faut un stationnement
acces_pmr | je me déplace en fauteuil roulant
vue_mer | un coin près des vagues
vue_mer | I want to be near the sea
climatisation | une salle climatisée
famille | une activité avec mon fils et ma fille
amis | avec ma bande de potes
amis | a night out with friends
halal | uniquement halal
vegetarien | vegan food
vegetarien | je ne mange que végétarien
calme | j'ai besoin de silence pour lire
calme | un endroit reposant
anime | des lieux avec du monde et de la musique
anime | sortir en boîte et danser
abordable | un budget serré
abordable | des prix bas
haut_de_gamme | une adresse luxueuse
haut_de_gamme | un hôtel prestigieux
authentique | un lieu fréquenté par les locaux
authentique | des endroits traditionnels
cafes,calme | un salon de thé tranquille
 | mon prénom est Karim
 | je suis arrivé hier
 | je suis médecin
 | bonne journée
restaurants | restaurant
restaurants | resto
restaurants | dîner
restaurants | déjeuner
restaurants | manger
restaurants | repas
restaurants | cuisine
restaurants | gastronomie
restaurants | couscous
restaurants | brik
restaurants | ojja
restaurants | lablabi
restaurants | poisson
restaurants | grillades
restaurants | pizza
restaurants | viande grillée
restaurants | fruits de mer
restaurants | plats
restaurants | food
restaurants | dinner
restaurants | lunch
cafes | café
cafes | cafés
cafes | espresso
cafes | cappuccino
cafes | thé
cafes | salon de thé
cafes | pâtisserie
cafes | gâteaux
cafes | chicha
cafes | coffee
cafes | tea
cafes | brunch au café
cafes | bambalouni et thé
culture | musée
culture | musées
culture | histoire
culture | monuments
culture | patrimoine
culture | ruines
culture | archéologie
culture | palais
culture | mosquée
culture | art
culture | exposition
culture | théâtre
culture | architecture
culture | museum
culture | palace
culture | ancient art
culture | heritage
culture | thermes romains
culture | mosaïques
rooftops | rooftop
rooftops | rooftops
rooftops | toit-terrasse
rooftops | bar en hauteur
rooftops | cocktails sur le toit
rooftops | roof
rooftops | skyline bar
activites | activités
activites | sport
activites | randonnée
activites | kayak
activites | vélo
activites | karting
activites | bowling
activites | balade
activites | parc
activites | natation
activites | plongée
activites | équitation
activites | yoga
activites | hiking
activites | outdoor
activites | loisirs
activites | excursion
wifi | wifi
wifi | wi-fi
wifi | internet
wifi | télétravail
wifi | télétravailler
wifi | ordinateur
wifi | laptop
wifi | coworking
wifi | connexion
wifi | travailler en ligne
wifi | remote work
terrasse | terrasse
terrasse | terrasses
terrasse | dehors
terrasse | extérieur
terrasse | jardin
terrasse | patio
terrasse | en plein air
terrasse | outside
terrasse | terrace
parking | parking
parking | stationnement
parking | se garer
parking | garer ma voiture
parking | place de parking
parking | voiturier
parking | car park
acces_pmr | pmr
acces_pmr | fauteuil roulant
acces_pmr | handicap
acces_pmr | handicapé
acces_pmr | mobilité réduite
acces_pmr | rampe
acces_pmr | ascenseur
acces_pmr | wheelchair
acces_pmr | béquilles
vue_mer | mer
vue_mer | plage
vue_mer | vagues
vue_mer | bord de mer
vue_mer | vue mer
vue_mer | corniche
vue_mer | littoral
vue_mer | côte
vue_mer | bord de l'eau
vue_mer | sea
vue_mer | beach
vue_mer | ocean view
vue_mer | sable
climatisation | climatisation
climatisation | clim
climatisation | climatisé
climatisation | climatisée
climatisation | air conditionné
climatisation | fraîcheur
climatisation | contre la canicule
climatisation | air conditioning
romantique | romantique
romantique | romantiques
romantique | en couple
romantique | en amoureux
romantique | mon chéri
romantique | ma chérie
romantique | ma femme
romantique | mon mari
romantique | fiancé
romantique | tête-à-tête
romantique | demande en mariage
romantique | romantic
romantique | date
romantique | my wife
famille | famille
famille | familial
famille | enfants
famille | bébé
famille | mon fils
famille | ma fille
famille | mes parents
famille | grands-parents
famille | poussette
famille | kids
famille | children
famille | family
amis | amis
amis | amies
amis | copains
amis | copines
amis | potes
amis | bande
amis | groupe
amis | collègues
amis | friends
amis | entre filles
amis | convivial
halal | halal
halal | viande halal
halal | nourriture halal
halal | sans porc
vegetarien | végétarien
vegetarien | végétarienne
vegetarien | végétariens
vegetarien | vegan
vegetarien | végane
vegetarien | légumes
vegetarien | salades
vegetarien | vegetarian
vegetarien | vegan meals
vegetarien | protéines végétales
calme | calme
calme | calmes
calme | tranquille
calme | paisible
calme | silence
calme | reposant
calme | détente
calme | repos
calme | sérénité
calme | quiet
calme | peaceful
calme | relaxing
calme | zen
anime | animé
anime | animés
anime | fête
anime | musique
anime | danser
anime | ambiance
anime | boîte de nuit
anime | discothèque
anime | bruit
anime | bruyant
anime | foule
anime | concert
anime | dj
anime | party
anime | lively
anime | nightclub
anime | crowded
anime | noisy
abordable | abordable
abordable | abordables
abordable | pas de grosses dépenses
abordable | petit budget
abordable | budget serré
abordable | économique
abordable | bon marché
abordable | prix bas
abordable | bons plans
abordable | réductions
abordable | étudiant fauché
abordable | cheap
abordable | affordable
haut_de_gamme | luxe
haut_de_gamme | luxueux
haut_de_gamme | luxueuse
haut_de_gamme | chic
haut_de_gamme | haut de gamme
haut_de_gamme | prestigieux
haut_de_gamme | raffiné
haut_de_gamme | élégant
haut_de_gamme | cher
haut_de_gamme | chers
haut_de_gamme | coûteux
haut_de_gamme | expensive
haut_de_gamme | luxury
haut_de_gamme | fancy
haut_de_gamme | standing
authentique | authentique
authentique | authentiques
authentique | traditionnel
authentique | traditionnels
authentique | typique
authentique | local
authentique | locaux
authentique | pépite
authentique | pépites
authentique | médina
authentique | souk
authentique | artisanal
authentique | méconnu
authentique | authentic
authentique | hidden gem
authentique | les habitants du coin
 | je cherche
 | j'aime
 | j'adore
 | je voudrais
 | un endroit
 | un lieu
 | des endroits
 | une sortie
 | demain
 | ce soir
 | le week-end
 | I like
 | I want
 | places
 | beaucoup
 | vraiment
 | surtout
 | plutôt
 | toujours
 | souvent
 | bon
 | bonne
 | petit
 | grand
 | trouver
 | avoir
 | être
 | aller
 | personne
 | ville
 | tunis
 | tunisie
 | vacances
 | montant
 | dépasser
 | vouloir
 | travail
 | médecin
 | arriver
restaurants | un resto sympa
restaurants | bien manger
restaurants | du poisson grillé
restaurants | de bons plats
restaurants | where to eat
cafes | un café
cafes | un coffee shop
cafes | des gâteaux et du thé
calme | paisible
calme | des endroits calmes
calme | quiet places
calme | relax
anime | animé
anime | des soirées animées
amis | avec mes copines
wifi | good wifi
wifi | une connexion rapide
climatisation | avec la climatisation
haut_de_gamme | le luxe
haut_de_gamme | chic
terrasse | dehors
terrasse | en plein air pour manger
culture | history
culture | les musées
culture | un site historique
vue_mer | la plage
vue_mer | la mer
romantique | romantique
famille | les enfants
famille | en famille
authentique | authentique
activites | des activités
rooftops | un rooftop
parking | un parking
 | salut à tous
 | bonjour tout le monde
 | je travaille
 | plutôt par ici
 | dans ce quartier
 | je ne veux dépasser aucun montant
cafes,calme | je cherche un café paisible
restaurants,romantique | un resto pour inviter ma fiancée
vue_mer | j'ai envie de voir la mer
culture | les vestiges antiques et les musées m'intéressent
famille | on vient avec trois enfants en bas âge
anime | j'aime quand il y a de la musique et qu'on danse
abordable | je n'ai pas beaucoup d'argent, plutôt économique
haut_de_gamme | j'apprécie le luxe
vegetarien | pas de viande, je suis végétarienne
wifi | j'ai besoin d'internet pour mon travail
parking | facile pour garer la voiture
acces_pmr | mon père est en fauteuil
terrasse | j'aime déjeuner dehors
rooftops | boire un verre sur un toit
activites | je veux faire des activités sportives
amis | on est un groupe d'amis
authentique | des adresses typiques que les touristes ignorent
halal | je veux que la nourriture soit halal
climatisation | la climatisation est indispensable
restaurants | je suis fan de cuisine italienne et de bons plats
cafes | un thé et des gâteaux
culture | l'histoire punique me passionne
calme | je préfère la tranquillité
vue_mer,restaurants | manger du poisson face à la mer
romantique | passer une soirée avec mon amoureux
anime,amis | faire la fête avec les copines
restaurants | where can I eat a good dinner
cafes,wifi | a coffee shop with good wifi
culture | I am interested in history and old monuments
calme | somewhere quiet to relax
activites | une balade à vélo
famille | des jeux pour les petits
abordable | prix étudiants
haut_de_gamme | un cadre chic et raffiné
 | je m'appelle Leila et j'ai trente ans
 | salut tout le monde
 | je travaille dans une banque
 | je reviens bientôt
"""

# Phrases jamais vues à l'entraînement, réservées à la mesure (commande « evaluer_ia »)
EVALUATION = """
restaurants | un endroit où l'on mange bien
restaurants,vue_mer | un restaurant face à la plage
cafes | je prends toujours un café le matin
cafes,wifi | un café avec internet pour réviser
culture | je veux visiter des monuments anciens
culture | les expositions de peinture
rooftops,romantique | un rooftop en amoureux
activites | pratiquer un sport nautique
activites,famille | des loisirs pour toute la famille
wifi | je dois pouvoir me connecter avec mon ordinateur portable
terrasse,calme | une terrasse calme
terrasse | j'adore être assis dans un jardin
parking | je conduis donc je dois pouvoir me garer
acces_pmr | je marche avec des béquilles
vue_mer | admirer la Méditerranée
vue_mer,calme | a quiet beach
climatisation | il fait trop chaud, je veux de la clim
romantique | surprendre mon épouse
romantique | a romantic evening
famille | avec ma fille de trois ans
famille | un lieu adapté aux bébés
amis | je sors toujours en groupe
amis,anime | danser avec mes amis
halal | la viande doit être halal
vegetarien | beaucoup de légumes dans l'assiette
calme | je fuis le stress et je veux me reposer
calme | un coin tranquille
anime | une ambiance festive
anime | écouter de la musique live
abordable | je veux dépenser peu
abordable | des tarifs étudiants
haut_de_gamme | un établissement élégant
haut_de_gamme | j'aime les belles adresses chics
authentique | la vraie Tunisie traditionnelle
authentique,restaurants | un petit restaurant typique
 | je m'appelle Nour
 | je suis enseignante à Sfax
 | on se voit lundi
 | je découvre le site
 | ma voisine m'en a parlé
"""


def charger(corpus):
    phrases, etiquettes = [], []
    for ligne in corpus.strip('\n').splitlines():
        codes, phrase = ligne.split('|', 1)
        phrases.append(phrase.strip())
        etiquettes.append({c.strip() for c in codes.split(',') if c.strip()})
    return phrases, etiquettes
