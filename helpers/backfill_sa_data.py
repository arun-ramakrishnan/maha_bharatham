#!/usr/bin/env python3
"""Append the missing Story Analysis block set to thin astika renders.

Files whose per-verse apparatus is intact but which end without the Story
Analysis block get a full block appended before the Recension note:
prose retelling (from the file's own Storyline), arc scene list, character
studies, themes, what-comes-next. All beats are derived from the file's
own headings and Storyline text — no outside claims.

Usage: backfill_sa.py --dry-run | --apply [file.md ...]
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

# hand-written synthesis per file stem: (retelling, characters, themes, next)
# arc beats are generated from headings; characters/themes/next written per block.
SA = {
    "astika_1_16_21-28": (
        "The half-formed Dawn finishes his sentence, and the curse turns out to be a mercy in disguise: Vinatā's second egg is safe, and the son inside it will one day free her. Aruṇa forbids all haste, then rises into the sky as the visible Dawn; the rising Sun beholds him, radiant as himself, and joyfully makes him his charioteer. Then, at his own appointed time, Garuḍa tears out of the second egg, abandons his mother's side, and takes to the sky hungry for the food the Creator has prepared.",
        ["Aruṇa — the elder son born half-formed; cursed yet honoured, he becomes the Sun's charioteer.",
         "Vinatā — the mother who keeps the second egg unbroken and waits.",
         "Garuḍa — the serpent-eater, born at his proper hour, instantly hungry and airborne."],
        ["The curse that hides a blessing.", "Timing as dharma: nothing forced, each birth at its own hour.", "Hunger as the newborn's first motive."],
        "The hungering Garuḍa's next flight opens the amṛta digression [1.17.1–13]."),
    "astika_1_17_1-13": (
        "The chapter opens mid-scene: Kadrū and Vinatā see Uccaiḥśravas approaching, and Śaunaka interrupts to ask how the nectar was churned, where, and by what cause something surpassing nectar itself came of it. Sauti rewinds the tale to golden Meru, blazing beyond the Sun, unreachable even in thought, where the gods of mighty energy ascend the jewelled summit and deliberate under vows. There Nārāyaṇa addresses Brahmā and gives the cosmic directive: let gods and Asuras churn the pitcher-like ocean together, casting in all herbs and jewels, and the nectar will come.",
        ["Śaunaka — the interrupting listener whose question opens the churning story.",
         "Kadrū and Vinatā — the sisters who behold the horse, not yet knowing what it will cost.",
         "Nārāyaṇa and Brahmā — the divine council that decrees the churn.",
         "The gods of mighty energy — the hosts who assemble on Meru."],
        ["Products before processes: the horse is shown before the churn that made it.",
         ["Inaccessibility as sanctity: Meru is closed to the unrighteous.", "Counsel before action: deliberation under vows precedes the cosmic labour."]],
        "The churning itself [1.18.1–20] begins: Mandara, the consents of Ocean and Tortoise, and the first poison."),
    "astika_1_18_1-20": (
        "Sauti backs up to the start of the enterprise. The gods fetch Mandara and cannot lift it, so Ananta tears it up roots and all. Three consents follow: the Ocean agrees for a share, the Tortoise offers his back, and Indra presses the mountain down with his thunderbolt. Vāsuki becomes the rope; the Asuras take the head end, the gods the tail. The churning begins and at once goes wrong: smoke and flame, venom in the water, and Hālāhala before any nectar, until gods and Dānavas alike are scorched and despondent.",
        ["The gods and Asuras — joint labourers whose pact turns poisonous.",
         "Ananta and Nārāyaṇa — the serpent-lifter and the divine anchor at the tail.",
         "The Ocean and the Tortoise-king — the two consented bases of the churn.",
         "Vāsuki — the churning-rope itself."],
        ["Cooperation without trust: enemies churn together.",
         "The labour precedes the gift: poison comes before nectar.",
         "Mountains and oceans as willing participants."],
        "With the poison in the water, the gods turn to Brahmā [1.18.21–40], and Rudra drinks the Hālāhala."),
    "astika_1_18_21-40": (
        "The churning has produced poison and no one can proceed. Brahmā fixes his mind on Hara, who comes; Rudra drinks the poison and holds it in his throat, which turns dark, and he is henceforth Nīlakaṇṭha. Work resumes and the churn shows its other face: smoke becomes cool rain-clouds, flowers fall from the peaks, but the ocean's creatures are crushed, the trees on Mandara catch fire, and elephants and lions die. Indra puts out the fire with rain, and loss turns into yield as resins, herb-saps and molten gold become the stuff of immortality, then water, milk and butter.",
        ["Brahmā — the summoner who does not solve the poison himself but calls Hara.",
         "Rudra / Nīlakaṇṭha — the drinker of Hālāhala, whose throat keeps the stain forever.",
         "Indra — the fire-quencher, who saves the burning mountain's creatures.",
         "The churners — exhausted gods and Asuras whose labour keeps yielding."],
        ["Poison held, not swallowed: the god who saves by containment.",
         "Destruction beside creation: the churn crushes and yields in the same motion.",
         "Transmutation: smoke to rain, saps to amṛta."],
        "The butter has come but not the nectar, and everyone is spent but Nārāyaṇa [1.18.41–60]."),
    "astika_1_18_41-60": (
        "The butter has come, but not the nectar, and the workers are finished: exhausted, languid, spent — all but Nārāyaṇa. Brahmā turns to him; Viṣṇu gives them strength and orders the churn renewed. Treasures emerge in procession: the Moon, Śrī in white, Surā, the snow-white steed, the Kaustubha jewel, Pārijāta and Surabhi, Airāvata, and Dhanvantari with the white pot. When the Dānavas shout \"Mine!\", Nārāyaṇa takes recourse to māyā, the bewildering Mohinī, and in a woman's form walks among them. Dazzled, they hand her the nectar; she seats the Daityas in rows and gives the drink to the gods.",
        ["Nārāyaṇa / Mohinī — the sustainer who renews the churn and then bewilders the Dānavas in a woman's form.",
         "Brahmā — the coordinator who turns to Nārāyaṇa when all are spent.",
         "Dhanvantari — the bearer of the white pot of amṛta.",
         "The Dānavas / Daityas — the shouters of \"Mine!\", dazzled out of their prize.",
         "The gods — the exhausted workers who at last drink."],
        ["Appearance over possession: māyā wins what strength could not.",
         "The parade of treasures as the churn's true yield.",
         "Renewal from the one who is never tired."],
        "The Daityas and Dānavas arm themselves and rush the gods [1.19.1–20]."),
    "astika_1_19_1-20": (
        "The cry at the end of the last chapter becomes action. The Daityas and Dānavas rush the gods; Viṣṇu with Nara carries the nectar out of their reach and gives it to the gods while Nara holds the attackers off with his bow. Then Rāhu, a Dānava, sits among the gods in a god's shape and drinks; when Moon and Sun denounce him, Viṣṇu's discus takes off his head, which does not die because it has tasted the drink. The head is flung to the sky, roaring, hating the two informers to this day.",
        ["Viṣṇu and Nara — the divine pair who protect and distribute the nectar.",
         "Rāhu — the impostor who steals a taste and keeps an immortal head.",
         "The Moon and the Sun — the denouncers who earn an undying enemy.",
         "The Daityas and Dānavas — the robbed aggressors."],
        ["Theft punished but not undone: the head that tasted nectar cannot die.",
         "Enmity born of exposure: eclipse as the head's lasting grudge.",
         "Distribution as the war's real stake."],
        "The battle widens as Nara and Nārāyaṇa enter the fray [1.19.21–33]."),
    "astika_1_19_21-33": (
        "The battle widens. Nara and Nārāyaṇa, the ancient pair, step into the fight. Viṣṇu sees Nara's celestial bow and is reminded of his own weapon; he thinks of the discus and it arrives from the sky. He hurls it, and Sudarśana passes through the Daityas by the thousands, blazing and drinking blood like a ghost. The Asuras rise into the sky and throw mountains; mountains hit mountains with thunder and the earth shakes. Nara splits the peaks with gold-tipped arrows. When the Asuras see the discus still blazing overhead, they go down into the earth and the salt sea. Mandara is returned home, and the nectar is given to Nara.",
        ["Nara and Nārāyaṇa — the ancient human-divine pair, warrior and seer.",
         "Viṣṇu / Sudarśana — the thought-summoned discus that breaks the Asuras.",
         "The Asuras / Daityas — the mountain-hurlers who finally go to ground."],
        ["Thought as weapon: the discus answers remembrance.",
         "Mountains against mountains: the scale of the war.",
         "Restoration after war: Mandara goes home."],
        "The churning is closed and the tale turns to the horse and the two sisters [1.20.1–19]."),
    "astika_1_20_1-19": (
        "The churning is over: thus the nectar was churned, and from it arose Uccaiḥśravas. Kadrū asks his colour; Vinatā says pure white and proposes a wager whose loser becomes the winner's slave. Kadrū, knowing the horse white, claims the tail is black and orders her thousand serpent sons into it as dark hairs. Most refuse, and she curses the refusers to burn in Janamejaya's snake-sacrifice. Brahmā approves the curse as a mercy for creatures, consoles Kaśyapa with the lore that cures poison, and Karkoṭaka, one serpent who obeyed, promises his mother he will make the tail black himself.",
        ["Kadrū — the deceiving mother who stakes the wager and curses her refusing sons.",
         "Vinatā — the honest loser about to become a bondmaid.",
         "The thousand serpent sons — the divided family: most refuse, some obey.",
         "Brahmā and Kaśyapa — the approving god and the consoled, poison-lore-receiving husband.",
         "Karkoṭaka — the one serpent who obeys and promises the trick."],
        ["A wager that enslaves a family.", "The curse of the refused command.", "Mercy disguised as cull: the sacrifice will end the serpents' suffering."],
        "The sisters walk to the ocean to see the horse [1.21.1–18]."),
    "astika_1_21_1-18": (
        "The wager is struck; now comes the walk. At dawn Kadrū and Vinatā leave Kaśyapa's āśrama and cross to the far shore to see Uccaiḥśravas themselves. Before the horse can be seen, the sea itself must be seen, and the chapter gives itself almost wholly to that sight: verse after verse piles up names for the ocean. Only in the final verse does the action land: the two sisters beheld the endless treasury of waters. The ekphrasis is the delay before the wager's judgment.",
        ["Kadrū and Vinatā — the two co-wives crossing the sky together.",
         "The Ocean — the many-named character of the chapter: gem-mine, Varuṇa's home, Nāga city, Viṣṇu's couch, Maināka's shelter."],
        ["Delay as drama: the sea must be seen before the horse is judged.", "The ocean as a catalogue of the cosmos.", "Sisters walking together toward a breaking."],
        "The serpents hold their own assembly while the sisters walk [1.22.1–12]."),
    "astika_1_22_1-12": (
        "The wager has its judges now. The serpents assemble: their mother's command must be obeyed, for an unfeeling mother crossed is a mother who burns, and if she is pleased she may release them from her own curse. So the thousand sons slip into the horse's tail as dark hairs and wait. Meanwhile the two co-wives, each certain of winning, set out across the sky for the far shore, and seven verses of ekphrasis follow the sea again, lashed by wind, dreadful with beasts, dancing with waves.",
        ["The serpent sons — obedient against their will, hoping for release.",
         "Kadrū and Vinatā — the co-wives crossing toward the judgment.",
         "The Ocean — again the ekphrastic subject."],
        ["Obedience under fear.", "Hope as the reward of compliance.", "The second sea-description: repetition deepens the walk."],
        "The far shore is reached and the wager lost [1.23.1–20]."),
    "astika_1_23_1-20": (
        "The far shore is reached in one verse and the wager is lost in the next. Both sisters see the horse radiant as moonbeams and its tail black. Kadrū binds her crestfallen sister in servitude, and Vinatā accepts the bondmaid's state. In that same interval the second egg answers: Garuḍa splits his shell and is born without his mother, forms at will, strength at will, a towering mass of kindled fire whose eyes flash lightning, a second Aurva fire risen into the sky. The gods panic and flee to Agni, bowing to him seated in his universal form.",
        ["Vinatā — the defeated, enslaved mother.",
         "Kadrū — the triumphant deceiver.",
         "Garuḍa / Suparṇa / Vainateya / Tārkṣya / Khageśvara / Nāga-bhakṣa (the fire-born bird, hymned under many names).",
         "Agni / Vibhāvasu — the gods' refuge, addressed by them.",
         "The gods and the Nāgas — the panicked beholders."],
        ["Names as power: the long name-lists identify the fire-born bird with every cosmic force.",
         "Birth as apocalypse: Garuḍa's blaze terrifies the gods.",
         "The mother's gift: forms at will, strength at will."],
        "The gods' hymn escalates into vṛtta metre and petition [1.23.21–29]."),
    "astika_1_23_21-29": (
        "The śloka hymn named him; the vṛtta hymn asks him. The gods escalate from identity to petition and the meter escalates with them: surging with might, irresistible, the Ender of both the constant and the transient, the enraged sun that scorches, risen like the fire of dissolution, bestower of boons, scorcher of the world by his splendor. Then the petition: protect the gods, be not wrathful, show compassion, attain calm; at thy roar the quarters tremble; be auspicious, bringer of happiness. The hymn ends in its answer: the withdrawal of the blaze.",
        ["The gods — escalating suppliants, shifting from śloka to vṛtta metre.",
         "Garuḍa / Suparṇa / Tārkṣya / Khageśvara / Vainateya (hymned as the Ender, the enraged sun, the fire of dissolution).",
         "Agni / Skanda (the gods' refuge)"],
        ["Petition after praise: first identify, then ask.", "Meter as escalation: the hymn grows heavier as the heat rises.", "The blaze withdrawn on request — power that is self-possessed."],
        "Garuḍa contracts his own blaze and comes to his mother [1.24.1–20]."),
    "astika_1_24_1-20": (
        "The great hymn is over and its effect immediate: Suparṇa beholds his tremendous body and contracts it of his own will. Mounting his elder brother Aruṇa on his back, he leaves his father's house and comes to his mother on the far shore, placing Aruṇa before the Sun. The poem cuts to a second, older story: the Sun was minded to burn the worlds, and the answer lies in a tale of Rāhu, who drank the nectar, was exposed by Moon and Sun, and torments the Sun so that wrath enters him.",
        ["Garuḍa / Suparṇa / Aruṇa / Kāśyapa / Vinatā (the family), Rāhu (the seizer), the Sun (the wrathful), the gods and Brahmā (the remedy's originators), Ruru and Pramati (the narrator and listener of the inset tale)"],
        ["Self-mastery: the blaze is set down unasked.", "Family carried: the elder brother on the younger's back.", "Wrath as a wound with a history: Rāhu's grudge explains the Sun's heat."],
        "The plan is carried out: Aruṇa becomes the Sun's charioteer [1.24.21–24]."),
    "astika_1_24_21-24": (
        "Brahmā's plan is carried out in a single sentence: Aruṇa does all that was spoken, Savitṛ rises screened by him, and the Sun's fire is spent in the small steady body of the unwanted son. Pramati closes the tale he was telling Ruru, then turns to the next question as the story moves to the serpents' journey and Kadrū's hymn. The colophon marks the place: the twenty-fourth adhyāya of the Āstīkaparva.",
        ["Aruṇa / Savitṛ (the Sun) / Brahmā / Pramati / Ruru"],
        ["The unwanted son as the world's shield.", "Frame-closure: a tale ends and the assembly moves on."],
        "Chapter 25: Vinatā carries Kadrū toward the Nāgas' abode [1.25.1–17]."),
    "astika_1_25_1-17": (
        "Garuḍa comes again to his mother's side on the far shore, where Vinatā sits defeated and scorched with grief, a bondmaid. Kadrū summons her in her son's presence and asks gently to be carried to the Nāgas' abode. Vinatā carries her; Garuḍa carries the serpents. He flies at the Sun, and the Nāgas scorch and faint in the sky. Kadrū, seeing her sons in that state, does the only thing she can: she praises Indra in eleven verses of tvam-tvam.",
        ["Kadrū / Vinatā / Garuḍa / the Nāgas / Indra / Śacī"],
        ["The bondmaid's labor: enslavement made visible.", "Praise as rescue: the only lever the mother has.", "The Sun as common enemy before it is a common friend."],
        "Indra answers the praise with cloud and rain [1.26.1–8]."),
    "astika_1_26_1-8": (
        "The hymn works. Indra covers the whole sky with dark blue clouds and tells them to rain amṛta. The firmament looks like a cosmos dissolving; the sky seems to dance with sheets of water. Moon and sun vanish behind cloud, and the Nāgas, who were scorching in mid-air, know supreme joy. Earth fills on every side and cool water sinks to Rasātala, the serpents' underworld. Covered with waves, the earth disappears, and the serpents with their mother arrive at Rāmaṇīyaka.",
        ["Indra / the clouds / the Nāgas / Kadrū / Vinatā / Garuḍa"],
        ["Rain as answer: the cool counter to the Sun.", "Underworld as refuge: Rasātala receives the water and the serpents.", "The storm as cosmic dissolution-image."],
        "Drenched and delighted, the Nāgas reach Viśvakarman's island [1.27.1–16]."),
    "astika_1_27_1-16": (
        "Drenched and delighted, borne by Suparṇa, the Nāgas reach an island made by Viśvakarman, an ocean-girdled forest of every fruit and flower, mansions and lotus ponds, clear celestial pools fanned by fragrant wind, sandalwoods leaping skyward and raining blossoms, Gandharvas and Apsarases at home. The serpents sport there and ask to be carried to another island. Garuḍa reflects and asks his mother why he must do the serpents' bidding. Vinatā confesses the enslavement, and the price is named: bring the amṛta.",
        ["The Nāgas (Kadrū's sons) / Suparṇa (Garuḍa) / Vinatā / Viśvakarman"],
        ["Beauty as delay: the island interlude before the price.", "The son's question breaks the silence.", "Enslavement confessed: the wager's cost finally spoken aloud."],
        "Garuḍa accepts the errand to win the amṛta [1.28.1–20]."),
    "astika_1_28_1-20": (
        "\"Bring the amṛta by your might and be free\" is answered with action: Vinatā names a Niṣāda settlement by the ocean and tells him to devour them and bring the amṛta. But the second half is the moral heart: never slay a Brāhmaṇa, inviolable like fire, for an angered Brāhmaṇa is fire and sun and poison and weapon. Garuḍa asks for the signs by which to know one, and Vinatā's answer is the epic's darkest identification.",
        ["Vinatā / Garuḍa / the Niṣādas / the Brāhmaṇa"],
        ["The line between food and sin.", "Reverence for the Brāhmaṇa as cosmic danger.", "Instructions as ethics: the errand carries rules."],
        "Garuḍa descends on the Niṣādas [1.28.21–25]."),
    "astika_1_28_21-25": (
        "The blessing finished, Garuḍa spreads his wings and comes down on the Niṣāda settlement famished, like another Destroyer Time. The five verses are one continuous motion: the bird sweeps in raising a sky-high dust cloud that dries the ocean bay and rocks the hillside trees; he opens a mouth of impossible size, blocking the road; the bewildered Niṣādas run straight into it like birds into a gale-tossed wood; the jaws shut. The instruction is executed with terrifying precision, but the chapter's last word is his hunger, bubhukṣitaḥ.",
        ["Garuḍa / the Niṣādas"],
        ["Hunger as character: the destroyer who is still unsatisfied.", "The camera-motion style of battle: five verses, one sweep.", "Obedience executed, appetite unspent."],
        "The undigested Brāhmaṇa emerges and Garuḍa flies to Kaśyapa [1.29.1–20]."),
    "astika_1_29_1-20": (
        "The glowing ember is not digested: a Brāhmaṇa and his wife come forth from Garuḍa's mouth unharmed, the bird having obeyed his mother's rule at the very moment it became costly. He flies to Kaśyapa, who asks a father's ordinary questions and hears an extraordinary answer: thousands eaten, still not full, so he needs other food before fetching the soma. Kaśyapa points to a sacred lake where an elephant perpetually drags a tortoise down; the two are brothers from a former life, and their tale \"increases detachment\": it begins with a quarrel over inheritance.",
        ["Garuḍa / Kaśyapa / the Brāhmaṇa and his wife / the elephant and tortoise (Vibhāvasu and Supratīka)"],
        ["The rule that costs something is the rule kept.", "Hunger as engine of the plot.", "Partition as the root of ruin: the inset tale's argument."],
        "The brothers quarrel and curse each other [1.29.21–40]."),
    "astika_1_29_21-40": (
        "Vibhāvasu's warning against partition is refused: Supratīka keeps demanding his share until the elder curses him into an elephant and the younger curses back into a tortoise. The two brothers, still deluded for wealth, live in a sacred lake: an elephant six yojanas tall trampling his elder brother, a tortoise ten yojanas around, both arrogant and still pursuing an ancient grudge. Kaśyapa's lesson lands, then the practical part: eat them and bring the amṛta. Kaśyapa performs a benedictory rite and arms his son with the Ṛcs, Yajus, Sāmans, purifications and oblations.",
        ["Vibhāvasu (elder, cursed into elephant) / Supratīka (younger, cursed into tortoise) / Kaśyapa / Garuḍa"],
        ["Division curses both parties, not just the greedy one.", "Grudge outlives body: hatred kept in animal wombs.", "Vedas as armour: the father's blessing is a weapon."],
        "Garuḍa lifts both beasts and breaks the Rauhiṇa bough [1.29.41–49]."),
    "astika_1_29_41-49": (
        "One talon for the elephant, one for the tortoise: Garuḍa lifts the cursed brothers out of the lake and flies up. He comes to a sacred ground of celestial trees whose golden branches tremble at his wings, passes to trees of gold and silver fruit and beryl branches washed by the sea. Among them the Rauhiṇa stands a thousand yojanas tall, home of birds, whose shade restores anyone who rests in it. The tree speaks: perch on my hundred-yojana bough and eat. The bird obeys, and the bough breaks. The chapter ends on the snap, meal uneaten, fight with the gods still ahead.",
        ["Garuḍa / the Rauhiṇa tree / the elephant and tortoise (still uneaten)"],
        ["The helper bough becomes the burden.", "Haste of the hungry: obeyed instruction breaks the tree.", "Cliffhanger by sound: the snap ends the chapter."],
        "The falling bough threatens the Vālakhilyas [1.30.1–20]."),
    "astika_1_30_1-20": (
        "The bough breaks under Garuḍa's feet, and underneath hang the Vālakhilyas, thumb-sized sages suspended upside down, who could have been crushed. The bird who ate by the thousand suddenly acts out of compassion: he holds the bough in his beak, flies with it, and earns a name: Garuḍa, bearer of a heavy burden, carrier of the serpents. He flies to Gandhamādana where Kaśyapa sits in austerity; the father sees a being like an upraised staff of Brahmā, blazing with the terror of Death. Knowing his purpose, Kaśyapa warns him not to be rash, then propitiates the sages.",
        ["Garuḍa / the Vālakhilyas / Kaśyapa"],
        ["Compassion interrupts appetite.", "Naming as biography: Garuḍa named for carrying.", "The father as brake on the son's power."],
        "The bough is dropped on a snowy mountain [1.30.21–40]."),
    "astika_1_30_21-40": (
        "Kaśyapa names a mountain no human can reach, its caves choked with snow. Garuḍa crosses a hundred thousand yojanas in an instant and drops the bough; the impact shakes the mountain-king, showers blossoms, shatters gem-studded peaks and lays the trees low like lightning-struck clouds. On that peak he eats the elephant and tortoise and springs aloft. Their death is the signal: portents erupt among the gods, Indra's thunderbolt flares, a meteor falls by day, weapons turn on their owners, the cloudless sky thunders. Terrified, Indra asks Bṛhaspati what foe is near.",
        ["Garuḍa / the mountain-king / the elephant and tortoise (eaten at last) / Indra / Bṛhaspati / the gods"],
        ["The meal completed as cosmic alarm.", "Portents as narrative punctuation: the gods' war-readiness announced by disorder.", "Cause and question: Indra sees effects before he knows the cause."],
        "Bṛhaspati names the thief of the amṛta [1.30.41–53]."),
    "astika_1_30_41-53": (
        "Bṛhaspati names the threat: the sky-ranging son of Kaśyapa and Vinatā has come to steal the soma, a bird of immeasurable strength, able to take any shape, who could accomplish even the impossible. Indra passes the warning to the guardians of the amṛta: arm, surround the nectar, let him not take it by force. The gods obey with wonder and resolve, donning golden armour, beryl-inlaid cuirasses, leather defences and every weapon, standing in a supreme array until the sky itself seems to descend, blazing. The upaparva's last preparatory verse is a tableau: the full armament of heaven waiting for one bird.",
        ["Bṛhaspati / Indra / the gods (guardians of the amṛta) / Garuḍa (offstage, named)"],
        ["The impossible made possible: the bird's strength described before he arrives.", "Armament as anxiety: the gods prepare against one foe.", "Tableau as cliffhanger: heaven fully armed, the bird still rising."],
        "The next range [1.31.x] begins the confrontation over the amṛta (⏳ pending render)."),
}
