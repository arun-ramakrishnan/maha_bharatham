#!/usr/bin/env python3
"""Repair the `sanskrit` column of the UNIFIED verse store (shlokas.duckdb).

Implements parva_parse.md §4.5 (mechanical) + §4.6 (glyph/pattern tier).
The 2026-12-07 §4.5 repairs landed on the legacy per-parva DBs; the
2026-12-08 unified re-ingest (normalize + attach from raw OCR slices)
reintroduced the concatenated-chunk duplication. Census 2026-12-09:
19,320/27,555 rows multi-marker; 5,728 identical-chunk dup groups.

Phases (all computed in memory first; --dry-run writes nothing):
  A. clean split  — identical chunk across a consecutive same-adhyaya
     span whose markers exactly cover the rows: split at markers.
  B. consensus    — per (adhyaya, verse) segment map from all cells
     (after A); assign the unique segment where all copies agree.
  E. markerless-complete — no-marker verse-shaped cells get their
     ॥ N ॥ marker appended (OCR lost only the number).
  C. pattern tier — unambiguous OCR artifacts: stray '|', standalone
     ASCII '1', '॥I', double danda, line-break hyphenation, and the
     systematic glyph misreads बुद्द्ध->बुद्ध, श्रद्दधा->श्रद्धा,
     द्ध्रा->द्धा.
  D. reading tier — explicit (parva, adhyaya, verse, old, new) table
     below; each fix guarded on `old` being present in the cell.

Changed rows get embedding=NULL (verse vectors are bilingual
english+sanskrit — §5 embed); re-run embed_alt to refill.
Unresolved rows (conflicting segments, missing segments, orphan
tails) are listed in the report for §4.5 method-2/manual handling —
never guessed.

Usage:
  .venv/bin/python3 helpers/fix_sanskrit.py --dry-run [--report FILE]
  .venv/bin/python3 helpers/fix_sanskrit.py --apply   [--report FILE]
--apply refuses to run unless the backup exists at
Parvas/db-backup/shlokas_backup.pre-sanskrit-fix.db.
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent))
import parva_io

DB = parva_io.SHLOKAS_DB
BACKUP = Path("/home/arun/Research/sanathanam/Parvas/db-backup/shlokas_backup.pre-sanskrit-fix.db")
MARK = re.compile(r"॥\s*([०-९]+)\s*॥")
DEV = str.maketrans("०१२३४५६७८९", "0123456789")

# Reading tier: witnessed fixes (story-render glosses / apparatus notes).
READING = [
    (1, 1, 265, "सङ्काताश्चैव", "सङ्ख्याताश्चैव"),
    (1, 1, 287, "वादशें", "वादर्शे"),
    (1, 1, 302, "नकल्कोऽध्ययनं", "न कल्कः अध्ययनं"),
    (1, 1, 302, "वेदविधिर्नकल्कः", "वेदविधिर्न कल्कः"),
    (1, 1, 302, "नकल्क- स्तान्येव", "न कल्कः तान्येव"),
    # 1.16.11-15: KM ed. page 478 (scan pp. 474-485, marker identity ११-१५),
    # book apparatus (1.16.11-15 variants) + EN glosses; blob split + NULL
    # fill, 2026-12-09 recovery (stories/COVERAGE.md 1.16.1-20 note).
    (1, 16, 11, None,
     ("यथावत्प्रार्थितं लब्ध्वा वरं तुष्टाभवत्तदा। "
      "कृतकृत्या तु विनता लब्ध्वा वीर्याधिकौ सुतौ ॥ ११ ॥")),
    (1, 16, 12,
     ("कद्दश्च लब्ध्या पुत्राणां सहस्रं तुल्यवर्चसाम्। "
      "धार्यौं प्रयत्रतो गर्भावित्युक्त्वा स महातपाः ॥ १२ ॥"),
     ("कद्रूश्च लब्ध्वा पुत्राणां सहस्रं तुल्यवर्चसाम्। "
      "धार्यौ प्रयत्नतो गर्भावित्युक्त्वा स महातपाः ॥ १२ ॥")),
    (1, 16, 13, "वरसंतुष्टे", "वरसन्तुष्टे"),
    (1, 16, 13, "कस्यपो", "कश्यपो"),
    (1, 16, 15,
     ("यथावत्परार्थितं लब्ध्या वरं तुष्टाभवत्तदा। कृतकृत्या तु विनता लब्ध्वा "
      "वीर्याधिकौ सुतौ ॥ १५ ॥"),
     ("जनयामास विप्रेन्द्र द्वे चाण्डे विनता तदा। "
      "तयोरण्डानि निदधुः प्रहृष्टाः परिचारिकाः ॥ १५ ॥")),
    # 1.3.23: OCR-read margin note "(soacciss)" inside the verse (witness:
    # EN 1.3.23 + apparatus commentary row for 1.3.22-24). Strip, keep verse.
    (1, 3, 23, "(soacciss) ", ""),
    # 1.197.19: blob carried verse 18 with a HALF-marker '॥ १८' (closing ॥
    # lost, invisible to MARK); row 1.197.18 already holds verse 18 — trim
    # the spill (witness: EN 1.197.19 matches only the v19 part).
    (1, 197, 19,
     ("निमित्तभूतस्त्रासीद्धिश्वामित्रः पराशर। "
      "राजा कल्माषपादश्च दिवमारुह्य मोदते ॥ १८ "), ""),
    # 2026-12-09 recovery pass (parva_parse §4.6): 3 NULL fills carved from
    # stray-copy blobs (misread 1->5 markers) + 38 orphan rows re-read from
    # the KM page images (whole-cell replace, EN-verified).
    # fills
    (1, 191, 16, None,
     'मण्डकनेत्रां स्वाकारां पीनोधसमनिन्दिताम्। सुवालधिं शङ्कुकर्णां चारुशृङ्गां मनोरमाम् ॥ १६ ॥'),
    (1, 219, 31, None,
     'असहायाश्च मे पुत्रा लूनपक्षा इव द्विजाः। त्त्वतः शृणु मे क्षत्तः सुसहायाः सुता मम। अद्य वै स्थिरसाम्राज्यमाचन्द्रार्क ममाभवत् ॥ ३१ ॥'),
    (3, 81, 111, None,
     'ऋषीणामवकाशः स्याद्यथा तुष्टिकरो महान्। कन्यातीर्थे नरः स्रात्वागोसहस्रफलं लभेत् ॥ १११ ॥'),
    # orphan rows: page transcription replaces the whole blob
    (1, 18, 53,  # 1.18.53
     'कूर्मेण तु तथेत्युक्त्वा पृष्ठमस्य समर्पितम्। तं शैलं तस्य पृष्ठस्थं वज्जेणन्द्रोऽभ्यपीडयत् ॥ १२ ॥ मन्थानं मन्दरं कृत्वा तथा योक्त्रं च वासुकिम्। देवा मथितुमारब्धाः समुद्रं निधिमम्भसाम्। अमृतार्थे पुरा ब्रह्मंस्तथैवासुरदानवाः ॥ ५३ ॥',
     'ततो जज्ञे महाकायस्तुदन्तो महागजः। कपिला कामवृक्षंश्च कौस्तुभमथाप्सरोगणाः। यतो देवास्ततो जग्मुरादित्यपथमाश्रिताः ॥ ५३ ॥'),
    (1, 24, 15,  # 1.24.15
     'सहाय एव कार्येषु न च कृच्छ्रेषु दृश्यते। पश्यन्ति ग्रस्यमानं मां सहन्ते वै दिवौकसः ॥ १५ ॥ । तस्माल्लोकविनाशार्थं ह्यवतिष्ठे न संशयः। एवं कृतमतिः सूर्यों ह्यास्तमभ्यगमद्गिरिम् ॥ १२ ॥',
     'ततो देवाः सर्वर्षिगणा उपगम्य पितामहम्। अब्रुवन्किमिवेहाय महाह्रादकृतं भयम् ॥ १५ ॥'),
    (1, 42, 15,  # 1.42.15
     'मया तु शममास्थाय यच्छक्यं कर्तुमद्य वै। तत्करिष्याम्यहं तात प्रेषयिष्ये नृपाय वै ॥ १५ ॥ मम पुत्रेण शप्तोऽसि बालेनाकृतबुद्धिना। ममेमां धर्षणां त्वत्तः प्रेक्ष्य राजन्नमर्षिणा ॥ १२ ॥',
     'सोऽभिगम्य ततः शीघ्रं नरेन्द्रं कुरुवर्धनम्। विवेश भवनं राज्ञः पूर्वे द्वार्थैनिर्वेदितः ॥ १५ ॥'),
    (1, 42, 35,  # 1.42.35
     'रक्षां च विदधे तत्र भिषजश्चौषधानि च। ब्राह्मणान्मन्त्रसिन्द्धांश्च सर्वतो वै न्ययोजयत् ॥ ३५ ॥ राजकार्याणि तत्रस्थः सर्वाण्येवाकरोच्च सः। मन्त्रिभिः सह धर्मज्ञः समन्तात्परिरक्षितः ॥ ३२ ॥',
     'श्रुतं हि तेन तद्भृशं तां राज्यसत्ताम्। तक्षकः पतगश्रेष्ठो नेत्यते यमसादनम् ॥ ३५ ॥'),
    (1, 66, 52,  # 1.66.52
     'मरीचेः कश्यपः पुत्रः कश्यपात्तु इमाः प्रजाः। प्रजज्ञिरे महाभागा दक्षकन्याख्रयोदश ॥ ११ ॥ अदितिर्दितिर्दनुः काला दनायुः सिंहिका तथा। क्रोधा प्राधा च विश्वा च विनता कपिला मुनिः ॥ ५२ ॥',
     'अमृतं ब्राह्मणा गावो गन्धर्वाप्सरसस्तथा। अप्यते कपिलायास्तु पुराणे परिकीर्तितम् ॥ ५२ ॥'),
    (1, 67, 45,  # 1.67.45
     'यान्कीर्तयित्वा मनुजः सर्वपापैः प्रमुच्यते। ब्रह्मणो हृदयं भित्वा निःसृतो भगवान्भूगुः ॥ ४५ ॥ भूगोः पुत्रः कविर्विद्धाऽ्छुक्रः कविसुतो ग्रहः। त्रैलोक्यप्राणयात्रार्थ वर्षावर्षे भयाभये। स्वयंभुवा नियुक्तः सन्भुवनं परिधावति ॥ ४२ ॥',
     'च्यवनं दीर्घतपसं धर्मान्तं यशस्विनम्। यः स रोषान्मुतो गर्भं मातुमोक्षाय भारत ॥ ४५ ॥'),
    (1, 67, 59,  # 1.67.59
     'धूम्रायास्तु धरः पुत्रो ब्रह्मविद्यो ध्रुवस्तथा। चन्द्रमास्तु मनस्विन्याः श्वासायाः श्वसनस्तथा ॥ ५९ ॥ रतायाश्चाप्यहः पुत्रः शाण्डिल्याश्च हुताशनः। प्रत्यूषश्च प्रभासश्च प्रभातायाः सुतौ स्मृतौ ॥ २० ॥',
     'शुकी च जनयामास शुकानेव यशस्विनी। कल्याणगुणसंपन्नां सवलक्षणपूर्जिता ॥ ५९ ॥'),
    (1, 93, 5,  # 1.93.5
     'एवमुक्तस्तया शक्रः संदिदेश सदागतिम्। प्रातिष्ठत तदा काले मेनका वायुना सह ॥ ५ ॥ अथापश्यद्वरारोहा तपसा दग्धकिल्बिषम्। मिश्वामित्रं तप्यमानं मेनका भीरुराश्रमे ॥ २ ॥',
     'पश्यतस्तस्य राजर्षेर्विसमतेजसः। विश्वामित्रस्ततस्तां तु विषमामनिन्दिताम् ॥ ५ ॥'),
    (1, 94, 59,  # 1.94.59
     'पैशाच आसुरश्चैव न कर्तव्यौ कदाचन। अनेन विधिना कार्यों धर्मस्यैषा गतिः स्मृता ॥ ५९ ॥ गान्धर्वराक्षसौ क्षत्रे धर्म्यों तौ मा विशङ्किथाः। पृथग्वा यदि वा मिश्रौ कर्तव्यौ नात्र संशयः ॥ २० ॥',
     'ततो धर्मधृतां मत्वा धर्मे चासक्तलं मनः। उवाच भगवान् स्थिततुष्टो सुमहातपाः ॥ ५९ ॥'),
    (1, 107, 105,  # 1.107.105
     'इदं वचनमाधत्स्व नास्ति वक्तास्य मत्समः। अन्यो जातो न जनिता न च कश्चन संप्रति ॥ १०५ ॥ एवमेतत्करिष्यामि यथा त्वमनुभाषसे। योऽस्यां जनिष्यते पुत्रः स नो राजा भविष्यति ॥ १०२ ॥',
     'इदं तु वचनं सौम्य कार्यं चैव निबोध मे। कौमारिकाणां शीलेन वक्तव्यमहमीरितम् ॥ १०५ ॥'),
    (1, 114, 5,  # 1.114.5
     'पुनर्भरतवंशस्य हेतुं सन्तानवृद्धये। वक्ष्यामि नियतं मातस्तन्मे निगदतः शृणु ॥ ५ ॥ ब्राह्मणो गुणवान्कश्चिद्द्धनेनोपनिमन्त्रयताम्। विचित्रवीर्यक्षेत्रेषु यः समुत्पादयेत्प्रजाः ॥ २ ॥',
     'त्वं हि पूर्वं कुलस्यास्य ज्येष्ठः श्रेष्ठश्च भारत। यथा च ते पितुर्वाक्यं मम कार्यं तथास्तव ॥ ५ ॥'),
    (1, 120, 35,  # 1.120.35
     'आमुक्तकवचः श्रीमान्देवगर्भः श्रियान्वितः। सहजं कवचं बिभ्रत्कुण्डलोद्योतिताननः ॥ ३५ ॥ अजायत सुतः कर्णः सर्वलोकेषु विश्रुतः। प्रादाद्य तस्यै कन्यात्वं पुनः स परमद्युतिः ॥ ३२ ॥',
     'मञ्जूषां रत्नसंपूर्णां कृत्वा बालसमाश्रिताम्। अस्रस्रजे कुमारं तं जले कुन्ती महाबलम् ॥ ३५ ॥'),
    (1, 166, 15,  # 1.166.15
     'स तेन मम कान्तेन तव पुत्रेण धीमता। बलादितो विनिष्पिष्य व्यपनीतो महात्मना ॥ १५ ॥ विकर्षन्तौ महावेगौ गर्जमानौ परस्परम्। पश्यैवं युधि विक्रान्तावेतौ च नरराक्षसौ ॥ १२ ॥',
     'अथास्यन्ये समाहृत्य विकर्षन्तो पुनः पुनः। दावाग्निमिव सहसा चक्रतुः पार्थिवं रजः ॥ १५ ॥'),
    (1, 167, 35,  # 1.167.35
     'वर्षवातातपसहो ह्ययं पुण्यो वनस्पतिः। पीतमात्रे तु पानीये क्षुत्पिपासे विनश्यतः ॥ ३५ ॥ तपसा शालिहोत्रेण सरो वृक्षश्च निर्मितः। कादम्बाः सारसा हंसाः कुर्यः कुररैः सह ॥ ३२ ॥',
     'युधिष्ठिरं महाप्राज्ञं सर्वधर्मेविशारदम् ॥ ३५ ॥'),
    (1, 143, 5,  # 1.143.5
     'ततो धनञ्चयं द्रोणः स्मयमानोऽभ्यभाषत। त्वयेदानीं प्रहर्तव्यमेतल्लक्ष्यं विलोक्यताम् ॥ ५ ॥ मद्धाक्यसमकालं ते मोक्तव्योऽत्र भवेच्छरः। वितत्य कार्मुकं पुत्र तिष्ठ तावन्मुहूर्तकम् ॥ २ ॥',
     'पश्याम्येकं गृध्रमिति द्रोणं पार्थोऽभ्यभाषत। न तु वृक्षं भवन्तं वा पश्यामीति च भारत ॥ ५ ॥'),
    (1, 157, 5,  # 1.157.5
     'पाण्डवास्तु रथान्युक्तान्सदश्वैरनिलोपमैः। आरोहमाणा भीष्मस्य पादौ जगृहुरार्तवत् ॥ ५ ॥ राज्ञश्च धृतराष्ट्रस्य द्रोणस्य च महात्मनः। अन्येषां चैव वृद्धानां कृपस्य विदुरस्य च ॥ २ ॥',
     'विदुरश्च महाप्राज्ञस्तथास्ये कुरुपुङ्गवाः। नगराश्च पुरुषव्याधानवियुः शोकक्लान्तिताः ॥ ५ ॥'),
    (1, 164, 5,  # 1.164.5
     'तत्र तेषु शयानेषु हिडिम्बो नाम राक्षसः। अविदूरे वनात्तस्माच्छालवृक्षं समाश्रितः ॥ ५ ॥ क्रूरो मानुषमांसादो महावीर्यपराक्रमः। प्रावृद्वलधरस्यामः पिङ्गाक्षो दारुणाकृतिः ॥ २ ॥',
     'विरूपरूपः पिङ्गाक्षः करालो घोरदर्शनः। पिशितेप्सुः क्षुधार्तोऽथ जघ्रे गन्धं यदृच्छया ॥ ५ ॥'),
    (1, 175, 15,  # 1.175.15
     'कुर्यान्न निन्दितं कर्म न नृशंसं करथंचन। इति पूर्वे महात्मान आपद्दधर्मविदो विदुः ॥ १५ ॥ श्रेयांस्तु सहदारस्य विनाशोऽद्य मम स्वयम्। ब्राह्मणस्य वधं नाहमनुमंस्ये कदाचन ॥ १२ ॥',
     'रक्षसाय च तत्सर्वं प्रापयित्व्यं भोजनम्। मोक्षयित्व्यं चात्मानमिति मे निश्चिता मतिः ॥ १५ ॥'),
    (1, 177, 15,  # 1.177.15
     'तदाऽशित्वा भीमसेनो मांसानि विविधानि च। मोदकानि च मुख्यानि चित्रोदनचयान्बहून् ॥ १५ ॥ ततोऽपिबद्दधिघटान्सुबहुन्द्रोणसंमितान्। तस्य भुक्तवतः पौरा यथावत्समुपार्जितान् ॥ १२ ॥',
     'आत्मानमेवोद्रिको भूतो राक्षसाय प्रदास्यति। तत्प्राप्स्यति स्वर्गं हन्त ओद्रिको युवा ॥ १५ ॥'),
    (1, 191, 56,  # 1.191.56
     'मण्डकनेत्रां स्वाकारां पीनोधसमनिन्दिताम्। सुवालधिं शङ्कुकर्णां चारुशृङ्गां मनोरमाम् ॥ ५६ ॥ पुष्टायतशिरोग्रीवां विस्मितः सोऽभिवीक्ष्यताम्। अभिनन्द्य स तां राजा नन्दिनीं गाधिनन्दनः ॥ १७ ॥',
     'आग्नेयं वारुणं चैन्द्रं याम्यं वायव्यमेव च। तिरस्कृत्य महात्मानं वसिष्ठं ब्रह्मणः सुतम् ॥ ५६ ॥'),
    (1, 193, 45,  # 1.193.45
     'दद्दशुस्तं महीपालमयोध्यावासिनो जनाः। पुरोहितेन सहितं दिवाकरमिवोदितम् ॥ ४५ ॥ स च तां पूरयामास लक्ष्म्या लक्ष्मीवतां वरः। अयोध्यां व्योम शीतांशुः शरत्काल इवोदितः ॥ ४२ ॥',
     'ततः प्रविश्य राजर्षिर्नगरीं सपुरमुत्तमम्। राज्ञश्चाज्ञया देवी वसिष्ठमुपचक्रमे ॥ ४५ ॥'),
    (1, 214, 15,  # 1.214.15
     'सा तत्र योषा रुदती जलार्थिनी गङ्गां देवीं व्यवगाह्य व्यतिष्ठत्। तस्याश्रुबिन्दुः पतितो जले यस्तत्पद्ममासीदथ तत्र काञ्चनम् ॥ १५ ॥ तद्भुतं प्रेक्ष्य वज्जी तदानीमपृच्छत्तां योषितमन्तिकाद्धै। का त्वं भद्रे रोदिषि कस्य हेतोर्वाक्यं तथ्यं कामयेऽहं ब्रवीहि ॥ १२ ॥',
     'तमब्रवीह वराजो ममेदं त्वं विहितं विदधुना वशे स्थितम्। ईशोऽहमस्मीति समनुप्रब्रुवन् हषा तमक्षैः सुभृशं प्रमतम् ॥ १५ ॥'),
    (1, 219, 35,  # 1.219.35
     'असहायाश्च मे पुत्रा लूनपक्षा इव द्विजाः। त्त्वतः शृणु मे क्षत्तः सुसहायाः सुता मम। अद्य वै स्थिरसाम्राज्यमाचन्द्रार्क ममाभवत् ॥ ३५ ॥ को हि द्ुपदमासाद्य मित्रं क्षत्तः सबान्धवम्। न बुभूषेद्भवेनार्थी गतश्रीरपि पार्थिवः ॥ ३२ ॥',
     'सविभृतौ विदुरस्य त्वां दोषं वक्तुं न शक्नुवः। विवक्रामिति वयावः किं त्वयैवं चिकीर्षितम् ॥ ३५ ॥'),
    (1, 229, 15,  # 1.229.15
     'ततो देवा भयं जम्मुरुग्रं दष्ट्या तयोस्तपः। तपोविघातार्थमथो देवा विम्मानि चक्रिरे ॥ १५ ॥ रख्नैः प्रलोभयामासुः खीभिश्चोभौ पुनःपुनः। न च तौ चक्रतुर्भङ्गं त्रतस्य सुमहाव्रतौ ॥ १२ ॥',
     'अभिभाष्य ततः सर्वास्ताहूत्राहेति विचुक्रुशुः। न च तौ चक्रतुर्भर्तॄन् व्रतस्य सुमहाव्रतौ ॥ १५ ॥'),
    (1, 234, 35,  # 1.234.35
     'शरणं च प्रपन्नास्मि त्वामद्य पुरुषोत्तम। दीनाननाथान्कौन्तेय परिरक्षसि नित्यशः ॥ ३५ ॥ साऽहं शरणमभ्येमि रोरवीमि च दुःखिता। याचे त्वां चाभिकामाहं तस्मात्कुरु मम प्रियम्। स त्वमात्मप्रदानेन सकामां कर्तुमर्हसि ॥ ३२ ॥',
     'इरावानं महाभागं महाबलपराक्रमम्। उदितेऽरुणतः सूर्यं कौरव्यस्य निवेशनात् ॥ ३५ ॥'),
    (1, 237, 5,  # 1.237.5
     'ततो वयं प्रव्यथिताः सर्वा भारतसत्तम। अयाम शरणं विप्रं तं तपोधनमच्युतम् ॥ ५ ॥ रूपेण वयसा चैव कन्दर्पेण च दर्पिताः। अयुक्तं कृतवत्यः स्म क्षन्तुमर्हसि नो द्विज ॥ २ ॥',
     'सर्वभूतेषु धर्मेज्ञं मैत्रं ब्राह्मणमुच्यते। सत्यं भवतु कल्याणं एष वादो मनीषिणाम् ॥ ५ ॥'),
    (1, 231, 5,  # 1.231.5
     'ततो देवर्षयः सर्वे सिद्द्वाश्च परमर्षयः। जग्मुस्तदा परमार्ति दृष्ट्या तत्कदनं महत् ॥ ५ ॥ तेऽभिजग्मुर्जितक्रोधा जितात्मानो जितेन्द्रियाः। पितामहस्य भवनं जगतः कृपया तदा ॥ २ ॥',
     'वैखानसा वालखिल्या वानप्रस्था मरीचिपाः। अजाश्चैवाविमूढाश्च तेजोगर्भास्तपोर्षिणः ॥ ५ ॥'),
    (3, 59, 15,  # 3.59.15
     'किं नु मे स्यादिदं कृत्वा किंनु मे स्यादकुर्वतः। किंनु मे मरणं श्रेयः परित्यागो जनस्य वा ॥ १५ ॥ मामियं ह्यनुरक्तैवं दुःखमाप्रोति मत्कृते। मद्धिहीना त्वियं गच्छेत्कदाचित्स्वजनं प्रति ॥ १२ ॥',
     'न चैषा तेजसा शक्या केऽप्यधृष्टव्यितुं पार्थ। यशस्विनी महाभागा मद्रतेऽयं पतिव्रता ॥ १५ ॥'),
    (3, 80, 50,  # 3.80.50
     'यस्य हस्तौ च पादौ च मनश्चैव सुसंयतम्। विद्या तपश्च कीर्तिश्च स तीर्थफलमश्नुते ॥ ९ ॥ प्रतिग्रहादपावृत्तः संतुष्टो येन केनचित्। अहंकारनिवृत्तश्च स तीर्थफलमश्नुते ॥ ५० ॥',
     'महाकालं ततो गच्छेद् वियताशनः। कोटितीर्थमुपस्पृश्य हयमेधफलं लभेत् ॥ ५० ॥'),
    (3, 81, 155,  # 3.81.155
     'ऋषीणामवकाशः स्याद्यथा तुष्टिकरो महान्। कन्यातीर्थे नरः स्रात्वागोसहस्रफलं लभेत् ॥ १५५ ॥ ततो गच्छेत धर्मज्ञ कन्यातीर्थमनुत्तमम्। कन्यातीर्थे नरः स्रात्वा अग्रिष्टोमफलं लभेत् ॥ ११२ ॥',
     'क्रियामन्त्रैः संयुक्तो ब्राह्मणः स्याद् संशयः। क्रियामन्त्रविहीनोऽपि तत्र सात्त्वा नरषभ। चीर्णव्रतो भवेद् द्विजद्वन्द्वमेतत्सुरत्नैः ॥ १५५ ॥'),
    (3, 147, 15,  # 3.147.15
     'अन्ये च शतशः शूरा विहङ्गाः कामरूपिणः। सर्वान्वो ब्राह्मणैः सार्थं वक्ष्यन्ति सहिताऽनघ। मन्दंमन्दं गमिष्यामि वहन्द्रुपदनन्दिनीम् ॥ १५ ॥ वैशम्पायन उवाच।',
     'एवं सुरमणीयानि वनान्युपवनानि च। आलोकयन्तस्ते जग्मुर्विशालां बदरीमनु ॥ १५ ॥'),
    (3, 181, 15,  # 3.181.15
     'यथा त्विदं मया प्राप्तं भुजङ्गत्वमरिदम। तदवश्यं त्वया मत्तः श्रोतव्यं शृणु यन्मम ॥ १५ ॥ इमामवस्थां संप्राप्तो ह्यहं कोपान्महर्षिणा। शापस्यान्तं परिप्रेप्सुः सर्वस्य कथयामि तत् ॥ १२ ॥',
     'त्वां चेदवश्यमायान्तमतिव प्रियदर्शनम्। अहमध्यपयोध्यामि विधानं पश्य यादृशम् ॥ १५ ॥'),
    (3, 241, 15,  # 3.241.15
     'स ताञ्छरैर्विनिर्भिद्य गजांश्च सुबहून्वने। रमणीयेषु देशेषु ग्राहयामास वै मृगान् ॥ १५ ॥ गोरसानुपयुञ्चान उपभोगांश्च भारत। पश्यन्स रमणीयानि वनान्युपवनानि च ॥ १२ ॥',
     'ऋष्यश्रंगा परमया युक्तो महेन्द्र इव वज्रभृता। यदृच्छया च तत्रस्थो धर्मपुत्रो युधिष्ठिरः ॥ १५ ॥'),
    (3, 245, 15,  # 3.245.15
     'ततस्तान्युधि दुर्धर्षान्सव्यसाची परंतपः। सान्त्वपूर्वमिदं वाक्यमुवाच खचरान्रणे ॥ १५ ॥ नैतद्वन्धर्वराजस्य युक्तं कर्म जुगुप्सितम्। परदाराभिमर्शश्च मानुषैश्च समागमः ॥ १२ ॥',
     'एकस्यैव वयं तात कुर्याम वचनं भुवि। यस्य शासनमाज्ञाय चरामो विगतज्वराः ॥ १५ ॥'),
    (3, 256, 15,  # 3.256.15
     'एवमुक्तस्तु कर्णेन धार्तराष्ट्रो विशांपते। पुरोहितं समानाय्य वचनं चेदमब्रवीत् ॥ १५ ॥ राजसूयं क्रतुश्रेष्ठं समाप्तवरदक्षिणम्। आहरस्व यथाशास्त्ं यथान्यायं यथाक्रमम् ॥ १२ ॥',
     'दीर्घायुजीविति च ते धृतराष्ट्रः पिता नृप। अतश्चापि विरुद्धस्ते कतुरेष नृपोत्तमः ॥ १५ ॥'),
    (3, 269, 15,  # 3.269.15
     'वयं पुनः सप्तदशेषु कृष्णे कुलेषु सर्वेऽनवमेषु जाताः। षद्यो गुणेभ्योऽभ्यधिका विहीना न्मन्यामहे द्रौपदि पाण्डुपुत्रान् ॥ १५ ॥ सा क्षिप्रमातिष्ठ गजं रथं वा न वाक्यमात्रेण वयं हि शक्याः। आशंस वा त्वं कृपणं वदन्ती सौवीरराजस्य पुनः प्रसादम् ॥ १२ ॥',
     'यथा किराती परवीरघाती निदध्नरथ्यो दिवतां मनांसि। मदन्तरे स्वब्द्रजिनीं प्रवेश्य कषां दहन्तीरिवोष्णागनु ॥ १५ ॥'),
    (3, 290, 15,  # 3.290.15
     'अनेन मृष्टनयनो भूतान्यन्तर्हितान्युत। भवान्द्रक्ष्यति यस्मै च भवानेतत्प्रदास्यति ॥ १५ ॥ तथेति रामस्तद्धारि प्रतिगृह्याभिसंस्कृतम्। चकार नेत्रयोः शौचं लक्ष्मणश्च महामनाः ॥ १२ ॥',
     'इन्द्रजित्कृतकर्मा तु पित्रे कर्म तदास्तमन्। निवेद्य पुनरागच्छज्जरयास्तशरः प्रहृतम् ॥ १५ ॥'),
    (3, 308, 5,  # 3.308.5
     'सा तु कन्या बहुविधं ब्रुवन्ती मधुरं वचः। अनुनेतुं सहस्रांशुं न शशाक मनस्विनी ॥ ५ ॥ न शशाक यदा बाला प्रत्याख्यातुं तमोनुदम्। भीता शापात्ततो राजन्दध्यौ दीर्घमथान्तरम् ॥ २ ॥',
     'साहमध्यं भृशं भीता गृहीत्वा च करे भ्रातम्। कथं स्वकार्यं कुर्यां वै प्रदानं हातमनः स्वयम् ॥ ५ ॥'),
    # 3.97.11-15 off-by-one (page 1730, EN witness): v11 text sat at the head
    # of row 15, v12 kept only its second half; v15's own verse was absent.
    (3, 97, 11, None,
     'ततो वायुः प्रादुरभूदधस्तस्य महात्मनः। शब्देन महता तात गर्जन्निव यथा घनः ॥ ११ ॥'),
    (3, 97, 12,  # 3.97.12
     'कुतो निष्क्रमितुं शक्तो मया जीर्णस्तु सोसुरः ॥ १२ ॥',
     'वातापे निष्क्रमस्वेति पुनः पुनरुवाच ह। तं प्रहस्याब्रवीद्राजन्नगस्त्यो मुनिसत्तमः। कुतो निष्कमितुं शतको मया जीर्णस्तु सोऽसुरः ॥ १२ ॥'),
    (3, 97, 15,  # 3.97.15
     'ततो वायुः प्रादुरभूदधस्तस्य महात्मनः। शब्देन महता तात गर्जन्निव यथा घनः ॥ १५ ॥ वातापे निष्क्रमस्वेति पुनः पुनरुवाच ह। तं प्रहस्याब्रवीद्राजन्नगस्त्यो मुनिसत्तमः।',
     'एते च नातिधनिनो धनाशा महती मम। यथाश्रतार्थविहितान्यासौविभागं प्रयच्छ नः ॥ १५ ॥'),
    # 3.97.15 second pass: the gloss witness flagged the garbled cluster
    # ासौविभागं; page 1730 reads यथाश्रत्वविहित्यान्यान्संविभागं (saṃvibhāgam).
    (3, 97, 15,  # 3.97.15
     'एते च नातिधनिनो धनाशा महती मम। यथाश्रतार्थविहितान्यासौविभागं प्रयच्छ नः ॥ १५ ॥',
     'एते च नातिधनिनो धनाशा महती मम। यथाश्रत्वविहित्यान्यान्संविभागं प्रयच्छ नः ॥ १५ ॥'),
]

def marks(s):
    return [int(m.group(1).translate(DEV)) for m in MARK.finditer(s or "")]

def segments(s):
    """[(marker, segment_text_incl_marker)], tail_after_last_marker."""
    out, pos = [], 0
    for m in MARK.finditer(s):
        out.append((int(m.group(1).translate(DEV)), s[pos:m.end()].strip()))
        pos = m.end()
    return out, s[pos:].strip()

PATTERN_RULES = [
    (re.compile(r"^।\s*"), ""),                               # leading orphan danda
    (re.compile(r"\|"), ""),                                  # stray pipe (OCR danda)
    (re.compile(r"(?<![०-९])\b1\b\s*"), ""),                 # standalone ASCII 1
    (re.compile(r"॥I+I*\s*"), "॥ "),                         # misread double danda
    (re.compile(r"।\s+(?=।)"), ""),                          # double-danda artifacts
    (re.compile(r"(?<=[\u0900-\u097F])-\s+(?=[\u0900-\u097F])"), ""),  # hyphenation (explicit range: [०-ॿ] literal misses)
    (re.compile(r"बुद्द्ध"), "बुद्ध"),                        # buddhi misread (468 rows)
    (re.compile(r"बु्द्ध"), "बुद्ध"),                         # buddha-variant misread
    (re.compile(r"श्रद्दधा"), "श्रद्धा"),                     # shraddha misread
    (re.compile(r"द्ध्रा"), "द्धा"),                          # shraddhasamanvitah misread
    (re.compile(r"\$*\[\s*B\s*O\s*R\s*I[^\]]*\]\$*"), ""),    # apparatus tags — incl. LaTeX-mangled '$$[ B O R I \, C E \ . 3 . 5 0 ]$$'; MUST run before the digit rules eat the tag's numbers
    (re.compile(r"^[0-9][0-9\s]*?(?=[\u0900-\u097F(])"), ""),  # leading ASCII digit run (page numbers)
    (re.compile(r"\s[0-9]+\s"), " "),                          # standalone ASCII digit tokens ([0-9] only: \d eats Devanagari)
    (re.compile(r"\s[0-9]+$"), ""),
]

def pattern_fix(s):
    for rx, rep in PATTERN_RULES:
        s = rx.sub(rep, s)
    return re.sub(r"  +", " ", s).strip()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only-phase", choices=["A", "B", "C", "D", "E"], default=None,
                    help="apply only rows whose LAST touching phase matches "
                         "(surgical applies; default: all changed rows)")
    ap.add_argument("--keys-file", type=Path, default=None,
                    help="restrict --apply to 'p.a.v' lines (the reviewed "
                         "accept list from the B/C review pass)")
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--dump-changed", type=Path, default=None,
                    help="also write every changed row as JSON lines "
                         "{k, phase, old, new} — the review surface for B/C "
                         "proposals before a blanket --apply")
    args = ap.parse_args()
    if args.apply == args.dry_run:
        sys.exit("pass exactly one of --dry-run / --apply")
    if args.apply and not BACKUP.is_file():
        sys.exit(f"refusing to apply: backup missing at {BACKUP}")

    lines = []
    def log(msg):
        print(msg)
        lines.append(msg)

    db = duckdb.connect(str(DB), read_only=not args.apply)
    rows = db.execute(
        "SELECT parva, adhyaya, verse, sanskrit FROM shlokas "
        "WHERE sanskrit IS NOT NULL AND sanskrit<>'' ORDER BY parva, adhyaya, verse").fetchall()
    cur = {(p, a, v): s for p, a, v, s in rows}
    new = dict(cur)  # proposed texts
    phase_of = {}

    # ---- Phase A: clean identical-chunk splits
    chunk_rows = defaultdict(list)
    for (p, a, v), s in cur.items():
        if len(marks(s)) > 1:
            chunk_rows[s].append((p, a, v))
    a_count = 0
    for s, keys in chunk_rows.items():
        ms = marks(s)
        parvas = {k[0] for k in keys}
        adhs = {k[1] for k in keys}
        if (len(parvas) == 1 and len(adhs) == 1 and len(keys) == len(ms)
                and ms == list(range(ms[0], ms[0] + len(ms)))
                and sorted(k[2] for k in keys) == ms):
            segs = dict(segments(s)[0])
            for (p, a, v) in keys:
                new[(p, a, v)] = segs[v]
                phase_of[(p, a, v)] = "A"
                a_count += 1
    log(f"phase A (clean split): {a_count} rows")

    # ---- Phase B: segment consensus on the post-A texts
    segmap = defaultdict(set)
    for (p, a, v), s in new.items():
        for mk, txt in segments(s)[0]:
            segmap[(p, a, mk)].add(txt)
    b_count = 0
    conflicts, missing = [], []
    for (p, a, v), s in list(new.items()):
        if phase_of.get((p, a, v)) == "A":
            continue
        cand = segmap.get((p, a, v), set())
        if len(cand) == 1:
            t = next(iter(cand))
            if t != s:
                new[(p, a, v)] = t
                phase_of[(p, a, v)] = "B"
                b_count += 1
        elif len(cand) > 1:
            conflicts.append((p, a, v, len(cand)))
        else:
            missing.append((p, a, v))
    log(f"phase B (consensus): {b_count} rows; conflicts={len(conflicts)} missing={len(missing)}")

    # ---- Phase E: markerless-complete cells (OCR lost only the number)
    # Verse-shaped cell (contains daṇḍa, plausible length, clean ending)
    # in a row whose verse has no segment anywhere: append ॥ N ॥.
    # Residue run 2026-12-09: 523 rows ((1,2)=288 summary verses etc.).
    dev_out = str.maketrans("0123456789", "०१२३४५६७८९")
    e_count = 0
    for (p, a, v), s in list(new.items()):
        if (p, a, v) in segmap or marks(s):
            continue
        t = s.strip()
        if 40 <= len(t) <= 220 and "।" in t and not t.endswith(("-", "।", ",")):
            new[(p, a, v)] = f"{t} ॥ {str(v).translate(dev_out)} ॥"
            phase_of[(p, a, v)] = "E"
            e_count += 1
    log(f"phase E (markerless-complete): {e_count} rows")

    # ---- Phase C: pattern tier (applies to every proposed text)
    c_count = 0
    for k, s in list(new.items()):
        t = pattern_fix(s)
        if t != s:
            new[k] = t
            phase_of.setdefault(k, "C")
            if phase_of[k] == "C":
                c_count += 1
    log(f"phase C (pattern tier): {c_count} rows (newly touched)")

    # ---- Phase D: reading tier (guarded explicit fixes)
    # old=None → fill-only: apply new_s when the cell is NULL/empty,
    # refuse when it already holds text (guard against clobbering).
    d_count = d_miss = 0
    for (p, a, v, old, new_s) in READING:
        s = new.get((p, a, v)) or ""
        if old is None:
            if s.strip():
                d_miss += 1
                log(f"  reading-tier MISS (guard): {p}.{a}.{v} "
                    f"fill refused, cell not empty: {s[:40]!r}")
                continue
            new[(p, a, v)] = new_s
            phase_of[(p, a, v)] = "D"
            d_count += 1
        elif old in s:
            new[(p, a, v)] = s.replace(old, new_s)
            phase_of[(p, a, v)] = "D"
            d_count += 1
        elif old in (cur.get((p, a, v)) or ""):
            # reading tier outranks phases A-C: a whole-cell reading witnessed
            # against the ORIGINAL cell replaces whatever they proposed.
            new[(p, a, v)] = cur[(p, a, v)].replace(old, new_s)
            phase_of[(p, a, v)] = "D"
            d_count += 1
        else:
            d_miss += 1
            log(f"  reading-tier MISS (guard): {p}.{a}.{v} expects {old!r}")
    log(f"phase D (reading tier): {d_count} applied, {d_miss} guard misses")

    changed = sorted(k for k in new if new[k] != cur.get(k))
    log(f"total changed rows: {len(changed)} "
        f"(A-only={sum(1 for k in changed if phase_of.get(k)=='A')}, "
        f"B={sum(1 for k in changed if phase_of.get(k)=='B')}, "
        f"C={sum(1 for k in changed if phase_of.get(k)=='C')}, "
        f"D={sum(1 for k in changed if phase_of.get(k)=='D')}, "
        f"E={sum(1 for k in changed if phase_of.get(k)=='E')})")
    for k in changed[:5]:
        log(f"  sample {k}: {(cur.get(k) or '')[:70]!r} -> {new[k][:70]!r}")
    if args.dump_changed:
        args.dump_changed.write_text(
            "".join(json.dumps({"k": list(k), "phase": phase_of.get(k),
                                "old": cur.get(k), "new": new[k]},
                               ensure_ascii=False) + "\n"
                    for k in changed),
            encoding="utf-8")
        log(f"changed rows dumped: {args.dump_changed} ({len(changed)} rows)")
    log(f"conflicts (manual): {len(conflicts)} rows — full list in report")
    lines.append(f"conflicts_full: {conflicts}")
    log(f"missing (manual): {len(missing)} rows — full list in report")
    lines.append(f"missing_full: {missing}")

    if args.report:
        args.report.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log(f"report written: {args.report}")

    if args.dry_run:
        db.close()
        log("DRY-RUN: no writes.")
        return

    db.execute("BEGIN TRANSACTION")
    applied = [k for k in changed
               if args.only_phase is None or phase_of.get(k) == args.only_phase]
    if args.keys_file:
        want = set()
        for ln in args.keys_file.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                want.add(tuple(int(x) for x in ln.split(".")))
        applied = [k for k in applied if k in want]
        log(f"  keys-file: {len(applied)} of {len(changed)} changed rows are "
            f"reviewed accepts; {len(changed) - len(applied)} left pending")
        absent = sorted(want - set(changed))
        if absent:
            log(f"  keys-file WARN: {len(absent)} listed keys propose no "
                f"change (already fixed/stale): {absent[:8]}")
    for (p, a, v) in applied:
        db.execute(
            "UPDATE shlokas SET sanskrit=?, embedding=NULL "
            "WHERE parva=? AND adhyaya=? AND verse=?",
            [new[(p, a, v)], p, a, v])
    db.execute("COMMIT")
    if args.only_phase is not None:
        log(f"  only-phase {args.only_phase}: {len(applied)} of {len(changed)} "
            f"changed rows applied; {len(changed) - len(applied)} left pending")
    left = db.execute(
        "SELECT count(*) FROM shlokas WHERE sanskrit IS NOT NULL AND "
        "len(regexp_extract_all(sanskrit, '॥\\s*[०-९]+\\s*॥')) > 1").fetchone()[0]
    log(f"APPLIED: {len(applied)} rows updated, embeddings nulled; "
        f"multi-marker rows remaining: {left} (conflicts+missing expected)")
    db.close()

if __name__ == "__main__":
    main()
