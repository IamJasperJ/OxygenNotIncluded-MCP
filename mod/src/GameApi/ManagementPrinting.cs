using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using Newtonsoft.Json.Linq;

namespace OniAiBridge.GameApi
{
    public sealed partial class OniGameApi
    {
        private static readonly FieldInfo CandidateContainers = typeof(CharacterSelectionController)
            .GetField("containers", BindingFlags.Instance | BindingFlags.NonPublic);
        private static readonly FieldInfo SelectedDeliverables = typeof(CharacterSelectionController)
            .GetField("selectedDeliverables", BindingFlags.Instance | BindingFlags.NonPublic);
        private static readonly MethodInfo ProceedPrinting = typeof(ImmigrantScreen)
            .GetMethod("OnProceed", BindingFlags.Instance | BindingFlags.NonPublic);
        private static readonly MethodInfo ConfirmRejectPrinting = typeof(ImmigrantScreen)
            .GetMethod("OnRejectionConfirmed", BindingFlags.Instance | BindingFlags.NonPublic);

        private static Telepad CurrentTelepad()
        {
            int id = ClusterManager.Instance.activeWorldId;
            return Components.Telepads.Items.FirstOrDefault(p => p != null && VisibleCell(CellOf(p.gameObject), id));
        }

        private static bool IsScreenOpen(ImmigrantScreen screen)
        {
            return screen != null && (screen.IsActive() || (screen.gameObject != null && screen.gameObject.activeInHierarchy));
        }

        private static ImmigrantScreen OpenPrintingScreen(Telepad pod)
        {
            var screen = ImmigrantScreen.instance;
            return IsScreenOpen(screen) && screen.Telepad == pod ? screen : null;
        }

        private static IList PrintingContainers(ImmigrantScreen screen)
        {
            if (CandidateContainers == null) throw new MissingFieldException("CharacterSelectionController.containers");
            return CandidateContainers.GetValue(screen) as IList;
        }

        private sealed class OfferToken
        {
            public string Id;
            public string Fingerprint;
        }

        private static ImmigrantScreen offerScreen;
        private static ConditionalWeakTable<MinionStartingStats, OfferToken> offerTokens =
            new ConditionalWeakTable<MinionStartingStats, OfferToken>();
        private static ConditionalWeakTable<CarePackageInfo, OfferToken> carePackageTokens =
            new ConditionalWeakTable<CarePackageInfo, OfferToken>();

        private static void ResetPrintingOffers(ImmigrantScreen screen)
        {
            if (ReferenceEquals(offerScreen, screen)) return;
            offerScreen = screen;
            offerTokens = new ConditionalWeakTable<MinionStartingStats, OfferToken>();
            carePackageTokens = new ConditionalWeakTable<CarePackageInfo, OfferToken>();
        }

        private static void TrackPrintingScreen()
        {
            if (!ReferenceEquals(offerScreen, null) && !IsScreenOpen(offerScreen))
                ResetPrintingOffers(null);
        }

        private static string PrintingOptionId(CharacterContainer container)
        {
            // RUNTIME: verify the candidate reference and displayed stats change on reroll.
            var stats = container.Stats;
            var fingerprint = container.GetInstanceID() + ":" + stats.Name + ":" +
                string.Join(",", stats.StartingLevels.OrderBy(pair => pair.Key, StringComparer.Ordinal)
                    .Select(pair => pair.Key + "=" + pair.Value)) + ":" +
                string.Join(",", stats.Traits.Select(t => t.Id).OrderBy(id => id, StringComparer.Ordinal));
            var token = offerTokens.GetValue(stats, key => new OfferToken());
            if (token.Id == null || token.Fingerprint != fingerprint)
            {
                token.Id = Guid.NewGuid().ToString("N");
                token.Fingerprint = fingerprint;
            }
            return token.Id;
        }

        private static string CarePackageOptionId(CarePackageContainer container)
        {
            var info = container.Info;
            var fingerprint = container.GetInstanceID() + ":" + info.id + ":" + info.quantity + ":" + (info.facadeID ?? "");
            var token = carePackageTokens.GetValue(info, key => new OfferToken());
            if (token.Id == null || token.Fingerprint != fingerprint)
            {
                token.Id = Guid.NewGuid().ToString("N");
                token.Fingerprint = fingerprint;
            }
            return token.Id;
        }

        public JObject PrintingStatus()
        {
            var immigration = Immigration.Instance;
            var pod = CurrentTelepad();
            bool available = immigration != null && pod != null && immigration.ImmigrantsAvailable;
            var screen = available ? OpenPrintingScreen(pod) : null;
            ResetPrintingOffers(screen);
            var options = new JArray();
            var carePackages = new JArray();
            int unavailable = 0;
            if (screen != null)
            {
                var containers = PrintingContainers(screen);
                if (containers != null)
                {
                    foreach (object container in containers)
                    {
                        var character = container as CharacterContainer;
                        if (character != null)
                        {
                            var stats = character.Stats;
                            if (stats == null || !stats.IsValid) { unavailable++; continue; }
                            var attributes = new JObject();
                            foreach (var pair in stats.StartingLevels) attributes[pair.Key] = pair.Value;
                            options.Add(new JObject { ["option_id"] = PrintingOptionId(character),
                                ["name"] = GameText.Clean(stats.Name), ["traits"] = new JArray(stats.Traits.Select(TraitRow)),
                                ["attributes"] = attributes });
                            continue;
                        }
                        var pkg = container as CarePackageContainer;
                        if (pkg != null && pkg.Info != null && !string.IsNullOrEmpty(pkg.Info.id))
                        {
                            carePackages.Add(new JObject {
                                ["option_id"] = CarePackageOptionId(pkg),
                                ["item_id"] = pkg.Info.id,
                                ["name"] = MaterialName(new Tag(pkg.Info.id)),
                                ["quantity"] = pkg.Info.quantity
                            });
                            continue;
                        }
                        unavailable++;
                    }
                }
            }
            // RUNTIME: immigration timers are game seconds, compare against the printing pod UI.
            return new JObject { ["available"] = available, ["world_id"] = ClusterManager.Instance.activeWorldId,
                ["time_remaining_s"] = immigration == null ? JValue.CreateNull() : new JValue(Math.Max(0, immigration.GetTimeRemaining())),
                ["total_wait_s"] = immigration == null ? JValue.CreateNull() : new JValue(immigration.GetTotalWaitTime()),
                ["options"] = options, ["care_packages"] = carePackages, ["unavailable_option_count"] = unavailable };
        }

        public JObject OpenPrinting()
        {
            var pod = CurrentTelepad();
            if (pod == null || Immigration.Instance == null || !Immigration.Instance.ImmigrantsAvailable)
                throw Unavailable("printing_not_ready");
            // RUNTIME: this UI initialization opens/generates the actual offer set without accepting it.
            if (OpenPrintingScreen(pod) == null) ImmigrantScreen.InitializeImmigrantScreen(pod);
            return PrintingStatus();
        }

        public JObject ChooseDuplicant(string optionId)
        {
            var pod = CurrentTelepad();
            var screen = pod == null ? null : OpenPrintingScreen(pod);
            if (screen == null || Immigration.Instance == null || !Immigration.Instance.ImmigrantsAvailable)
                throw Unavailable("printing_not_ready");
            ResetPrintingOffers(screen);
            var containers = PrintingContainers(screen);
            var character = containers == null ? null : containers.OfType<CharacterContainer>()
                .FirstOrDefault(c => c != null && c.Stats != null && c.Stats.IsValid && PrintingOptionId(c) == optionId);
            if (character == null) throw UnknownEntity("option_id", new JValue(optionId));
            if (SelectedDeliverables == null || ProceedPrinting == null)
                throw new MissingMemberException("CharacterSelectionController selection");
            var selected = SelectedDeliverables.GetValue(screen) as IList;
            if (selected == null) throw Unavailable("printing_not_ready");
            // RUNTIME: clear existing selections, use the actual selected candidate and the UI confirmation handler.
            foreach (var delivery in selected.OfType<ITelepadDeliverable>().ToArray())
                screen.RemoveDeliverable(delivery);
            character.SelectDeliverable();
            if (!screen.IsSelected(character.Stats)) throw Unavailable("printing_not_ready");
            ProceedPrinting.Invoke(screen, null);
            return new JObject { ["accepted"] = !IsScreenOpen(screen) || !Immigration.Instance.ImmigrantsAvailable,
                ["option_id"] = optionId };
        }

        public JObject ChooseCarePackage(string optionId)
        {
            var pod = CurrentTelepad();
            var screen = pod == null ? null : OpenPrintingScreen(pod);
            if (screen == null || Immigration.Instance == null || !Immigration.Instance.ImmigrantsAvailable)
                throw Unavailable("printing_not_ready");
            ResetPrintingOffers(screen);
            var containers = PrintingContainers(screen);
            var pkg = containers == null ? null : containers.OfType<CarePackageContainer>()
                .FirstOrDefault(c => c != null && c.Info != null && !string.IsNullOrEmpty(c.Info.id) && CarePackageOptionId(c) == optionId);
            if (pkg == null) throw UnknownEntity("option_id", new JValue(optionId));
            if (SelectedDeliverables == null || ProceedPrinting == null)
                throw new MissingMemberException("CharacterSelectionController selection");
            var selected = SelectedDeliverables.GetValue(screen) as IList;
            if (selected == null) throw Unavailable("printing_not_ready");
            foreach (var delivery in selected.OfType<ITelepadDeliverable>().ToArray())
                screen.RemoveDeliverable(delivery);
            // RUNTIME: CarePackageContainer.SelectDeliverable registers carePackageInstanceData with ImmigrantScreen.
            pkg.SelectDeliverable();
            bool isSelected = (pkg.carePackageInstanceData != null && screen.IsSelected(pkg.carePackageInstanceData))
                || screen.IsSelected(pkg.Info);
            if (!isSelected) throw Unavailable("printing_not_ready");
            ProceedPrinting.Invoke(screen, null);
            return new JObject { ["accepted"] = !IsScreenOpen(screen) || !Immigration.Instance.ImmigrantsAvailable,
                ["option_id"] = optionId };
        }

        public JObject RejectPrinting()
        {
            var pod = CurrentTelepad();
            if (pod == null || Immigration.Instance == null || !Immigration.Instance.ImmigrantsAvailable)
                throw Unavailable("printing_not_ready");
            var screen = OpenPrintingScreen(pod);
            if (screen != null)
            {
                if (ConfirmRejectPrinting == null) throw new MissingMethodException("ImmigrantScreen.OnRejectionConfirmed");
                ConfirmRejectPrinting.Invoke(screen, null);
            }
            else pod.RejectAll();
            return PrintingStatus();
        }
    }
}
