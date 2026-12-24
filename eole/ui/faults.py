"""Pannes de l'aspirateur en clair. Le robot ne donne qu'un numéro (propriété 2.2, sans explication dans sa spécification) ;
leur sens vient de dreame-vacuum (Tasshack, MIT), qui connaît le X20+ ; les textes sont à nous. Numéro absent d'ici :
« Erreur n° N »."""

from __future__ import annotations

from ..i18n import tr


def fault_text(code) -> tuple[str, str]:
    """(ce qui arrive, que faire), deux phrases sans point final à la première ; numéro 0 : le robot n'a rien précisé."""
    if not code:
        return tr("L'aspirateur signale une erreur"), ""
    free, flat = tr("Dégagez-le, puis relancez-le."), tr("Reposez-le à plat sur le sol, puis relancez-le.")
    unwrap = tr("Retirez-la et enlevez ce qui s'y est enroulé.")
    mop = tr("Remettez-la en place, puis relancez-le.")
    table = (
        ({1, 6}, tr("Ses roues ne touchent plus le sol"), flat),
        ({2}, tr("Il croit être au bord du vide"),
         tr("Essuyez les capteurs sous l'aspirateur et relancez-le loin des escaliers.")),
        ({3, 5}, tr("Son pare-chocs est coincé"), tr("Tapotez-le doucement et retirez ce qui le gêne.")),
        ({4}, tr("Il est penché"), flat),
        ({11, 14, 51}, tr("Filtre bouché ou encore humide"), tr("Nettoyez le filtre ou laissez-le sécher.")),
        ({12}, tr("Brosse principale coincée"), unwrap),
        ({13}, tr("Brosse latérale coincée"), unwrap),
        ({8}, tr("Bac à poussière absent"), tr("Remettez-le en place dans l'aspirateur.")),
        ({9}, tr("Réservoir d'eau absent"), tr("Remettez-le en place dans l'aspirateur.")),
        ({10}, tr("Réservoir d'eau vide"), tr("Remplissez-le, puis relancez l'aspirateur.")),
        ({15, 31}, tr("Coincé, ou roue gauche bloquée"), tr("Dégagez-le et retirez ce qui gêne ses roues.")),
        ({16, 32}, tr("Coincé, ou roue droite bloquée"), tr("Dégagez-le et retirez ce qui gêne ses roues.")),
        ({17}, tr("Coincé : il ne peut plus tourner"), free),
        ({18}, tr("Coincé : il ne peut plus avancer"), free),
        ({80, 81, 90, 95, 200}, tr("Coincé"), free),
        ({91}, tr("Coincé entre les tables et les chaises"), free),
        ({92}, tr("Coincé dans un passage étroit"), free),
        ({93}, tr("Coincé sur un seuil"), free),
        ({94}, tr("Coincé sous un meuble"), free),
        ({96, 226}, tr("Arrêté par un obstacle"), tr("Retirez l'obstacle, puis relancez-le.")),
        ({97}, tr("Arrêté devant une personne ou un animal"), tr("Laissez-lui le passage, puis relancez-le.")),
        ({47, 61, 62, 63, 64}, tr("Passage bloqué"), tr("Ouvrez les portes et dégagez le passage, puis relancez-le.")),
        ({82, 98}, tr("Il glisse sur le sol"), tr("Essuyez le sol et ses roues, puis relancez-le.")),
        ({99}, tr("Il glisse sur un tapis"), tr("Posez-le hors du tapis, puis relancez-le.")),
        ({55}, tr("Il est sur un tapis"), tr("Posez-le hors du tapis, puis relancez-le.")),
        ({59, 65, 66, 67}, tr("Il est dans une zone interdite"), tr("Posez-le en dehors, puis relancez-le.")),
        ({78}, tr("Il est dans une zone masquée de la carte"), tr("Posez-le ailleurs, puis relancez-le.")),
        ({41}, tr("Champ magnétique trop fort"), tr("Éloignez-le de l'aimant, puis relancez-le.")),
        ({48, 49, 79}, tr("Sa tourelle laser est gênée"), tr("Retirez ce qui la bloque, sur le dessus de l'aspirateur.")),
        ({7, 24, 25, 26, 27, 38, 39, 40, 54, 56, 57, 58}, tr("Un de ses capteurs est sale ou en panne"),
         tr("Essuyez ses capteurs ; si cela continue, redémarrez l'aspirateur.")),
        ({19}, tr("Il ne trouve pas sa base"), tr("Vérifiez qu'elle est branchée et que rien ne la cache.")),
        ({28, 117}, tr("Sa base n'a pas de courant"), tr("Vérifiez qu'elle est bien branchée.")),
        ({20, 75}, tr("Batterie trop faible"), tr("Reposez-le sur sa base.")),
        ({21}, tr("Il ne charge pas"), tr("Essuyez ses contacts de charge et ceux de sa base.")),
        ({29}, tr("Batterie trop chaude ou trop froide"), tr("Attendez qu'elle revienne à une température normale.")),
        ({69, 70, 126}, tr("Serpillière décrochée"), mop),
        ({74, 85}, tr("Serpillière mal posée"), mop),
        ({71, 72}, tr("La serpillière ne tourne plus"), tr("Retirez ce qui la bloque, puis relancez-le.")),
        ({101, 104, 121}, tr("Sac à poussière plein, ou conduit bouché"),
         tr("Changez le sac ou dégagez le conduit de la station.")),
        ({102, 103}, tr("Station ouverte, ou sac à poussière absent"),
         tr("Vérifiez le sac et refermez le couvercle de la station.")),
        ({105}, tr("Réservoir d'eau propre absent"), tr("Remettez-le en place dans la station.")),
        ({107, 116}, tr("Presque plus d'eau propre"), tr("Remplissez le réservoir d'eau propre de la station.")),
        ({106, 108, 118}, tr("Réservoir d'eau sale plein ou absent"), tr("Videz-le et remettez-le en place.")),
        ({109, 110, 125}, tr("L'eau sale ne s'évacue plus"), tr("Nettoyez le réservoir d'eau sale et son conduit.")),
        ({111}, tr("Bac de lavage mal posé"), tr("Remettez-le en place dans la station.")),
        ({112, 114, 119}, tr("Bac de lavage à nettoyer"), tr("Nettoyez le bac de lavage de la station.")),
    )
    for codes, what, todo in table:
        if code in codes:
            return what, todo
    return tr("Erreur n° {n}").format(n=code), tr("Redémarrez l'aspirateur si elle revient.")
