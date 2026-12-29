# MakerDesk

Application web à héberger sur un NAS Synology, pour gérer ses bobines de filament, ses fichiers 3D et son imprimante Bambu Lab. Elle lit l'imprimante par le réseau local et déduit le filament utilisé de chaque bobine. Elle s'appelait « Suivi filament » : le paquet, son dossier et ce dépôt gardent ce nom pour que les mises à jour continuent.

## Versions Windows et Mac

La même application s'installe sur un PC (Windows 10 ou 11, 64 bits), sans NAS. L'installateur se trouve dans les [Releases](https://github.com/Hillman35/suivi-filament/releases). Le suivi tourne en arrière-plan, avec une icône près de l'horloge, tant que le PC est allumé. L'application n'est accessible que depuis ce PC. Les données sont dans `%LOCALAPPDATA%\SuiviFilament` et une sauvegarde est écrite chaque jour dans `Documents\Suivi filament\Sauvegardes`.

Le code de `app/` est commun ; `windows/` et `mac/` ne contiennent que l'emballage. À chaque envoi, GitHub construit l'installateur et l'essaie sur un vrai Windows avec une imprimante simulée. Pour publier une version Windows : changer `windows/VERSION` et `windows/NOUVEAUTES.txt`, puis fusionner dans `main`. Les PC installés la proposent alors dans leurs réglages. La version Mac (puce Apple) est un essai, construite de la même façon mais jamais publiée.

## Installation par le Centre de paquets (la plus simple)

1. Dans DSM, ouvrez **Centre de paquets**, puis **Installation manuelle**.
2. Choisissez le fichier `SuiviFilament-….spk` et acceptez l'avertissement : le paquet ne vient pas de Synology.
3. Ouvrez « MakerDesk » depuis le menu principal de DSM. Cela marche aussi à distance par QuickConnect : tout utilisateur connecté à DSM y a accès. Sur votre réseau, `http://ADRESSE-DU-NAS:8484` s'ouvre sans connexion.

Pour mettre à jour, installez de la même façon le nouveau `.spk` : les données sont conservées. Passez ensuite à « Premiers réglages ». Les sections « Installation avec Container Manager », « Sauvegarde et mise à jour » et `APP_PASSWORD` ne concernent que Container Manager.

## Mises à jour depuis le Centre de paquets

À partir de la version 1.4, l'application sert de source de paquets au NAS. À faire une seule fois : **Centre de paquets**, **Paramètres**, **Sources de paquets**, **Ajouter**, avec l'emplacement `http://127.0.0.1:8484/paquets`. L'application doit être démarrée. Le Centre de paquets propose ensuite les nouvelles versions publiées dans le dossier `paquets` de ce dépôt.

Le Centre de paquets garde en mémoire la réponse de ses sources. Si une version publiée n’apparaît pas, utilisez le bouton **Proposer la mise à jour dans le Centre de paquets** des **Réglages** (version 1.6 et suivantes), ou supprimez puis rajoutez la source.

À la désinstallation, le Centre de paquets affiche un avertissement et propose de tout supprimer ou de garder le dossier partagé. **Tout supprimer** efface les bobines, l'historique, les réglages, les fichiers 3MF et les sauvegardes écrites par l'application. Les fichiers que vous avez ajoutés ou modifiés vous-même restent. DSM ne laisse pas un paquet retirer un dossier partagé : supprimez-le ensuite dans **Panneau de configuration**, **Dossier partagé**. Pour garder une copie, faites d'abord une sauvegarde dans **Réglages**, **Base de données**, et rangez-la ailleurs. Elle s'importe au même endroit. Le code d'accès de l'imprimante est à ressaisir.

Pour publier une version : `sh synology/publier.sh 1.4.1-0007 "Ce qui change"`, puis commit et push.

## Ce qu'il faut

- Pour le `.spk`, un NAS sous DSM 7. Pour l'autre méthode, DSM 7.2 ou plus récent avec le paquet **Container Manager** (il n'est pas proposé sur tous les modèles : cherchez-le dans le Centre de paquets).
- L'imprimante et le NAS sur le même réseau. Si son adresse IP change, l'application la retrouve par son numéro de série.
- Une carte SD dans l'imprimante (A1, A2L, P1, X1) ou une clé USB (P2S, P3C, X2D, H2, H3C). Sur les X1, activez aussi l'option « Store sent files on external storage » de Bambu Studio ; les A1, A2L et P1 rangent leurs fichiers d'elles-mêmes. Sur les modèles à clé USB, voyez « Modèles pris en charge ».

## Installation avec Container Manager

1. Décompressez `suivi-filament.zip`.
2. Dans **File Station**, ouvrez le dossier partagé `docker` et envoyez-y tout le dossier `suivi-filament`, y compris le sous-dossier `data`.
3. Ouvrez **Container Manager**, puis **Projet** et **Créer**.
4. Donnez le nom `suivi-filament`, choisissez le dossier `docker/suivi-filament` comme chemin et acceptez d'utiliser le fichier `docker-compose.yml` déjà présent.
5. Terminez l'assistant. La première construction télécharge quelques composants, le NAS doit donc avoir accès à Internet.
6. Ouvrez `http://ADRESSE-DU-NAS:8484`.

Si le port 8484 est déjà pris, changez le nombre de gauche dans `docker-compose.yml`.

## Modèles pris en charge

Tous les modèles à filament actuels : A1, A1 mini, A2L, P1P, P1S, P2S, P3C, X1, X1 Carbon, X1E, X2D, H2S, H2D, H2D Pro, H2C et H3C, avec AMS, AMS lite, AMS 2 Pro et AMS HT, ainsi que les AMS intégrés à la H3C et à la P3C. L'application reconnaît le modèle et adapte ses réglages, le nom des emplacements et ses conseils.

Tout a été vérifié avec des messages simulés, repris des fichiers de Bambu Studio et de projets libres, pas sur de vraies machines.

Sur les modèles à clé USB (P2S, P3C, X2D, H2, H3C), le bouton **Imprimer** de Bambu Studio garde en général le fichier dans la mémoire interne, que l'application ne peut pas lire. C'est ce que rapportent des utilisateurs ; nous ne l'avons pas vérifié sur une vraie machine. L'impression est suivie, mais sans son poids. Deux solutions :

- Dans Bambu Studio, choisissez **Envoyer**, puis **Externe**, et lancez l'impression depuis l'écran de l'imprimante.
- Ou, dans l'**Historique**, cliquez sur **Joindre le fichier découpé** et donnez le `.gcode.3mf` obtenu avec « Exporter fichier tranché du plateau » dans Bambu Studio.

Pour changer d'imprimante, cherchez ou saisissez la nouvelle dans les **Réglages** : elle remplace l'ancienne. Bobines, historique et fichiers sont conservés, les emplacements repartent de zéro. L'application suit une imprimante à la fois.

Si la recherche ne trouve rien, vérifiez que le pare-feu de DSM laisse entrer le port UDP 2021. Elle ne voit pas une imprimante placée sur un autre réseau : saisissez alors son adresse.

## Statut de l'imprimante

En haut de la page, un schéma montre l'imprimante reconnue, ses AMS, la bobine de chaque emplacement et le chemin du filament engagé jusqu'à la buse. Il se dessine d'après ce que l'imprimante annonce. Touchez une bobine pour dire laquelle c'est. **Actualiser** relit l'état tout de suite ; sinon il se met à jour tout seul.

Pendant une impression, l'étape en cours est affichée : chauffe, nivellement, nettoyage de la buse, purge, raison d'une pause… Avant la première couche, la liste des étapes prévues par l'imprimante montre où elle en est ; ensuite, c'est le numéro de la couche. La page se met à jour toutes les 5 secondes : une étape très courte peut ne pas apparaître.

## Caméra et lumière

Sous le schéma, **Voir la caméra** affiche l'image de l'imprimante et **Lumière** allume ou éteint sa lampe. Les deux fonctionnent en mode Cloud comme en mode LAN, sans mode développeur. Chaque appareil doit donner une fois le code d'accès de l'imprimante.

La caméra se lit sur les A1, A1 mini, A2L, P1P et P1S, avec une image toutes les une à deux secondes environ. Les autres modèles diffusent une vidéo que l'application ne lit pas. L'application ne se connecte à la caméra que pendant que vous la regardez, et n'enregistre aucune image. L'imprimante et le NAS doivent pouvoir communiquer par le port 6000.

## Mode Cloud ou mode LAN

Dans les **Réglages**, **Cloud** est le choix de départ : l'application suit les impressions et ne commande que la lumière, et Bambu Handy continue de fonctionner.

**LAN** ajoute des commandes : pause, reprise, arrêt, chargement, déchargement et recharge automatique. L'imprimante ne les accepte que si son mode LAN et son mode développeur sont activés sur son écran. Bambu Handy et l'envoi par le cloud ne fonctionnent alors plus avec elle. **Vérifier les commandes** indique si elle les accepte.

Chaque appareil doit donner une fois le code d'accès de l'imprimante avant de pouvoir la commander. Changer ce code retire l'autorisation à tous. Charger et décharger sont impossibles pendant une impression, et se font sur l'écran pour les H3C, les P3C et le chargement d'une bobine externe.

## Premiers réglages

1. Ouvrez les **Réglages** avec la roue dentée en haut à droite, puis choisissez **Chercher l'imprimante sur le réseau**, ou saisissez vous-même son adresse IP et son numéro de série. Le code d'accès, affiché sur l'écran de l'imprimante, est toujours à saisir.
2. Appuyez sur **Tester l'accès aux fichiers**.
3. En haut de la page, touchez chaque emplacement pour indiquer la bobine qui s'y trouve. Les bobines Bambu avec puce sont ensuite reconnues automatiquement.

## Enregistrer l'original ou le découpé

Dans l'**Historique**, chaque impression suivie propose jusqu'à deux fichiers :

- **L'original** est le projet modifiable. L'imprimante ne le reçoit pas. L'application le garde quand vous passez par **Importer un fichier**, puis le relie à l'impression qui porte le même nom. **Joindre l'original** ou **Changer l'original** permet de choisir vous-même.
- **Le découpé** est le fichier envoyé à l'imprimante. Bambu Studio peut l'ouvrir pour l'aperçu et l'impression, sans pouvoir modifier l'objet ni redécouper.

Avec Chrome ou Edge et une adresse en https (QuickConnect), la fenêtre « Enregistrer sous » permet de choisir le nom et le dossier. Sinon, c'est un téléchargement classique, dont vous choisissez le nom.

Les copies occupent 5 Go au maximum, à changer dans les **Réglages**. Au-delà, les plus anciennes sont effacées. Elles ne sont pas dans la sauvegarde.

### Ranger par dossier

Après la vérification d'un fichier 3MF, **Importer** et **Envoyer vers Bambu Studio** demandent le dossier de destination (Figurines, Bureau, Garage..., à créer sur place si besoin) et le nom du fichier. Fermer sans choisir n'enregistre rien. **Impression 3D**, **Catalogue de fichiers 3D** montre ces dossiers : créer, renommer, supprimer, déplacer ou renommer un fichier, le rouvrir, l'enregistrer ou l'effacer. Supprimer un dossier n'efface aucun fichier 3MF, ils passent dans **Sans dossier**.

Ce sont de vrais sous-dossiers du dossier des copies : vous pouvez aussi les gérer dans File Station ou l'Explorateur, l'application suit. Un fichier importé ou rangé ne compte pas dans la place maximale et n'est jamais effacé tout seul, même par une purge. Un même contenu importé deux fois n'est gardé qu'une fois, dans le dernier dossier choisi.

### Choisir le dossier

Sur le NAS, l'assistant d'installation demande le nom d'un dossier partagé, **SuiviFilament** au départ. DSM le crée s'il n'existe pas, et l'application y range les copies. Chaque mise à jour repropose le nom actuel : gardez-le pour ne rien changer, ou donnez-en un autre pour y déplacer les copies. À la désinstallation, vous choisissez de le vider ou de le garder. La base de données reste dans le dossier interne du paquet. Un dossier choisi dans l'application est conservé tant que vous gardez le même nom.

Dans les **Réglages**, onglet **Fichiers 3MF**, **Changer** permet de choisir un dossier partagé ou un de ses sous-dossiers. DSM doit y autoriser l'application : **Panneau de configuration**, **Dossier partagé**, sélectionnez le dossier, **Modifier**, onglet **Permissions**, choisissez **Utilisateur du système interne** dans la liste déroulante, puis **Lecture/écriture** pour **SuiviFilament**.

Les copies existantes sont déplacées une par une. L'application n'efface que les copies qu'elle a créées. Si vous modifiez une copie, elle est à vous : l'application ne l'effacera pas. Si le dossier devient inaccessible (disque débranché, dossier chiffré verrouillé), rien n'est oublié.

## Libérer la carte SD

Dans les **Réglages**, **Voir et libérer la carte SD** liste les fichiers d'impression (`.3mf` et `.gcode`, à la racine et dans `cache`). Vous choisissez ceux à supprimer, un par un ou plusieurs à la fois, puis vous confirmez. C'est définitif, mais l'historique et les poids enregistrés restent dans l'application.

Une option, désactivée au départ, supprime le fichier après chaque impression réussie, une fois son poids enregistré. Les fichiers présents à l'activation sont conservés, ainsi que ceux des impressions ratées ou sans poids. Un modèle copié ensuite à la main puis imprimé sera supprimé lui aussi.

L'application ne supprime rien pendant une impression, ne formate pas la carte et ne touche pas aux vidéos. En dehors de ces suppressions, de la lumière et des commandes du mode LAN, elle lit seulement l'imprimante.

## Catalogue Bambu Lab

La fiche d'une bobine propose les gammes et couleurs publiées par Bambu Lab avec Bambu Studio, sur GitHub. Le NAS cherche une nouvelle version au plus une fois par semaine, ou avec **Actualiser**. Sans accès à Internet, la copie livrée avec l'application est utilisée.

**Filaments**, **Catalogue Bambu Lab** montre toutes les couleurs, celles que vous avez en stock, et un lien vers leur page dans la boutique européenne. Le stock en ligne est affiché séparément pour la recharge et la version avec bobine, et les boutons **Recharge** et **Avec bobine** ne gardent que les couleurs vendues sous ce format, en stock ou non. Le format vient des fiches de la boutique : quand elle ne le précise pas, l'application l'indique. **Vérifier le stock en ligne** le relit tout de suite, au plus une fois par minute.

Les photos des couleurs appartiennent à Bambu Lab. Elles ne sont ni dans ce dépôt ni dans le paquet : le NAS lit une petite version de chacune sur la boutique, une seule fois, pour votre usage.

## Autres marques

**Filaments**, **Autres marques** est un catalogue que vous remplissez vous-même : marque, matière, couleur, poids et prix. **Ajouter au stock** crée une bobine neuve de la référence dans **Mes bobines**. Une bobine d'une autre marque que Bambu Lab, ajoutée au stock, entre aussi dans ce catalogue. Corriger une référence corrige ses bobines ; la supprimer ne touche pas au stock.

## Voir et filtrer le stock

Dans **Mes bobines**, **Scanner** lit une étiquette à QR code ou un code-barres et montre tout le stock de cette couleur, matière par matière (PLA Basic, PLA Matte…), avec le nombre de bobines et les grammes. Rien n'est ajouté. Depuis le résultat, vous pouvez ouvrir la fiche de la bobine, ou l'ajouter. Trois filtres trient aussi la liste par couleur, matière et format.

Le format, **Avec bobine** ou **Recharge**, se choisit à l'ajout d'une bobine et se change dans **Modifier**. Les bobines enregistrées avant la 1.37 sont au format non précisé. Les nuances sont regroupées par grande couleur d'après leur nom, puis leur teinte.

Les bobines du même filament (même marque, même matière, même couleur) sont réunies sur une seule carte, avec ou sans recharge. La carte montre le poids total, puis le pourcentage, le format et l'emplacement de chaque bobine. Touchez-la pour choisir une bobine et ouvrir sa fiche : chacune garde son poids, son emplacement et son historique.

## Peser une bobine

Dans la fiche d'une bobine, **Ou poids sur la balance** calcule le filament restant : l'application déduit le poids de la bobine vide. Elle compte 211 g pour une bobine Bambu Lab (Bambu Reusable Spool) et 250 g pour les autres marques. Ce poids se corrige bobine par bobine dans **Modifier**, **Bobine vide**.

À l'ajout d'une bobine, la case **Poids lu sur la balance, bobine comprise** fait le même calcul. Elle est cochée d'office pour une bobine Bambu Lab au format **Avec bobine**. Pour une autre marque ou une recharge montée sur une bobine, cochez-la vous-même. L'import d'un tableau a la même case pour toutes ses lignes, sauf les recharges.

Avant la 1.46.1, 250 g étaient déduits aussi pour Bambu Lab. La mise à jour corrige ce poids sur les bobines déjà enregistrées, sauf si vous en aviez saisi un autre. Leur filament restant ne change pas : une bobine pesée avant cette version est comptée 39 g trop bas, il suffit de la repeser.

## Scanner les codes-barres

Pour ajouter tout un stock d'un coup, **Importer une bobine**, **Importer un tableau** lit un fichier Excel (.xlsx) ou CSV. Un modèle à remplir est proposé, mais vos propres colonnes conviennent aussi. Un aperçu montre chaque ligne, et rien n'est enregistré avant votre accord.

Dans **Filaments**, **Importer une bobine**, **Scanner** ouvre l'appareil photo du téléphone (ou un choix de photo sur ordinateur). Le code est lu dans le navigateur, la photo n'est pas envoyée au NAS. Un lecteur USB ou Bluetooth qui écrit comme un clavier convient aussi : déclarez-le et essayez-le dans les **Réglages**, puis scannez directement sur cette page.

Bambu Lab ne publie pas ses codes-barres. La liste livrée vient de l'[Open Filament Database](https://github.com/SimplyPrint/open-filament-database) (licence MIT) et ne couvre pas toutes les couleurs. Un code inconnu est retenu dès la première bobine enregistrée avec lui, quelle que soit la marque. `python3 outils/codes_barres.py` prépare une liste à jour. Les licences des éléments d'autres auteurs sont dans `app/LICENCES.md`.

## Étiquettes à QR code

Dans **Filaments**, **Générer un QR code** imprime une étiquette par bobine : QR code, matière, couleur et marque. La fiche d'une bobine a aussi son bouton **Étiquette**. Le papier peut être une feuille A4 à découper ou autocollante (24 ou 21 étiquettes), ou une étiqueteuse (rouleau de 50 × 30 mm, ou taille à régler). Imprimez à l'échelle 100 %, sans marges. Pour une étiqueteuse qui passe par sa propre application, comme NIIMBOT, **Créer l'image** donne une image de chaque étiquette, à ouvrir dans cette application.

L'appareil photo du téléphone ouvre la fiche de la bobine, si le téléphone est sur le même réseau que le NAS et si le port 8484 est accessible. L'adresse du NAS est écrite dans le QR code : gardez-la fixe. Un lecteur 2D qui écrit comme un clavier ouvre aussi la fiche, dans l'application, quelle que soit cette adresse et même s'il est réglé en clavier américain.

## Importer un fichier 3MF

Dans **Impression 3D**, **Importer un fichier**, choisissez votre 3MF ou déposez-le. Vous pouvez aussi le déposer sur n'importe quelle page de l'application. L'application compare les filaments du fichier avec votre stock. Le fichier est lu dans le navigateur. Rien n'est enregistré tant que vous n'avez pas choisi **Importer** ou **Envoyer vers Bambu Studio**. Seul un fichier découpé contient les poids ; sinon, seules les matières et les couleurs sont comparées, plateau par plateau.

L'image de l'objet est celle que Bambu Studio enregistre dans le fichier. S'il n'y en a pas, l'application le dit.

### Changer les couleurs

Pour changer une couleur, choisissez une autre bobine pour ce filament : **Mettre ces couleurs dans le fichier** apparaît, déjà coché. **Importer** ou **Envoyer vers Bambu Studio** utilise alors une copie avec les couleurs de vos bobines. Le fichier d'origine n'est pas modifié. Les modèles peints au pinceau suivent aussi.

- La copie est à découper dans Bambu Studio. Une découpe déjà présente en est retirée, car sa purge est prévue pour les anciennes couleurs. La purge entre les couleurs est recalculée ; les poids affichés restent ceux de l'ancienne découpe.
- Seule la couleur change. Si la bobine est d'une autre matière, choisissez aussi ce filament dans Bambu Studio.
- L'image de l'objet garde les anciennes couleurs.
- Un fichier prêt à imprimer, sans l'objet, ne peut pas être modifié : partez du projet .3mf.

### Ouvrir dans Bambu Studio

**Envoyer vers Bambu Studio** ouvre le fichier dans le logiciel, sans lancer d'impression. S'il manque du filament, l'application le signale et laisse le choix. Le navigateur dépose le fichier sur le NAS, qui le propose pendant 15 minutes à une adresse impossible à deviner, puis l'efface. L'ordinateur doit donc être sur le même réseau que le NAS, avec le port 8484 accessible. Bambu Studio ne connaît pas votre NAS et demande de confirmer : répondez Oui.

## Acheter les bobines manquantes

Après la vérification d'un 3MF, l'application liste les couleurs Bambu à acheter, avec un lien vers chaque page de la boutique européenne. Elle n'ajoute rien au panier et ne commande rien : la boutique n'accepte pas de panier préparé par un lien. Pour afficher les prix et la disponibilité, le NAS lit la page publique de la gamme, au plus une fois toutes les 6 heures.

## Base de données : sauvegarder, importer, purger

Dans les **Réglages**, onglet **Base de données** :

- **Sauvegarder la base** télécharge un fichier avec les bobines, l'historique, les codes-barres et les réglages. Il ne contient ni le code d'accès de l'imprimante, ni les images, ni les fichiers 3MF.
- **Importer une sauvegarde** remplace tout ce qui est enregistré. Le fichier passe d'un NAS à un PC ou à un Mac, et d'une ancienne version à une plus récente.
- **Purger la base** efface l'historique, les bobines, ou tout. Les réglages et l'impression en cours restent. Il faut écrire EFFACER pour confirmer.

Une sauvegarde est écrite avant chaque purge et chaque import. Les cinq dernières sont dans **Revenir en arrière**.

Sur le NAS, une sauvegarde est aussi écrite chaque jour où la base change dans le sous-dossier **Base de données** du dossier partagé de l'application. Les 30 dernières sont gardées. **Importer depuis ce dossier** les relit, ainsi que celles que vous y déposez. La base en service reste dans le dossier interne du paquet. Les fichiers 3MF et les images des impressions effacées sont perdus.

## Bon à savoir

- Le poids est celui calculé à la découpe, ce n'est pas une mesure. Pour une impression arrêtée, il est estimé selon l'avancement. Tout se corrige dans **Historique**, ou en pesant la bobine.
- Une impression commencée et finie pendant que le NAS est éteint n'est pas vue. Ajoutez-la avec **Ajouter une consommation**.
- En mode Cloud, l'application ne commande que la lumière de l'imprimante et le mode développeur n'est pas nécessaire. Il ne l'est que pour les commandes du mode LAN.
- N'ouvrez pas ce port sur Internet. Pour protéger la page chez vous, remplissez `APP_PASSWORD` dans `docker-compose.yml`.
- Le code d'accès est enregistré en clair dans `data/filaments.db`.

## Sauvegarde et mise à jour

Tout est dans le dossier `data`. Pour mettre à jour, arrêtez le projet, remplacez le reste des fichiers sans toucher à `data`, puis choisissez **Construire** dans Container Manager.
