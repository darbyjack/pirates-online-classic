"""Mini benchmark entry point shared by all packaging candidates.

Imports the two expensive data modules and the English localizers and
prints fingerprints that must match across candidates (source, Nuitka,
Panda build_apps, python-build-standalone bundle):

    QUESTS 1309 1307
    LOOKUP Chapter1.rung1
    NPCS 602 301
    LOCALE_ATTRS 4577

Run from a directory whose ../resources/phase_2/etc resolves (the dev
checkouts do), as WeaponGlobals reads WeaponGlobals.pkl by that path
when __debug__ is true.
"""
import builtins
import sys

builtins.__dev__ = False

from pirates.quest.QuestDB import QuestDict, questIntDict, getQuestIdFromQuestInt
from pirates.leveleditor import NPCList
from pirates.piratesbase import PLocalizerEnglish

print('QUESTS', len(QuestDict), len(questIntDict))
print('LOOKUP', getQuestIdFromQuestInt(1000))
print('NPCS', len(NPCList.NPC_LIST), len(NPCList.getNPCKeys()))
print('LOCALE_ATTRS', len(dir(PLocalizerEnglish)))
