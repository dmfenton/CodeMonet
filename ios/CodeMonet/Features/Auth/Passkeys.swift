import AuthenticationServices
import FentonMobileCore
import SwiftUI
import UIKit

/// Apple's passkey sheet, presented over the app's active window. One
/// passkey for relying party `dmfenton.net` signs in to every Fenton app
/// (Platform `swift/README-Passkeys.md`).
@MainActor
enum PasskeySheet {
    static func authenticator() -> SystemPasskeyAuthenticator {
        SystemPasskeyAuthenticator { presentationWindow() }
    }

    private static func presentationWindow() -> ASPresentationAnchor {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        guard let scene = scenes.first(where: { $0.activationState == .foregroundActive }) ?? scenes.first
        else { return ASPresentationAnchor() }
        return scene.keyWindow ?? scene.windows.first ?? UIWindow(windowScene: scene)
    }
}

/// What to tell the person after a passkey ceremony fails. `nil` means show
/// nothing: they dismissed the sheet themselves.
enum PasskeyErrorPresentation {
    static func message(for error: Error) -> String? {
        switch error {
        case PasskeyError.canceled:
            return nil
        case PasskeyError.refused:
            return "That passkey wasn't accepted. Use the emailed link instead."
        case PasskeyError.signedOut:
            return "Sign in again to manage passkeys."
        case MobileAPIError.transport:
            return "Network error"
        default:
            return "Passkey sign-in failed. Use the emailed link instead."
        }
    }
}

/// Lists, adds and removes the signed-in person's passkeys. They are shared
/// by every Fenton app, so a passkey added in Chef shows up here too.
struct PasskeysView: View {
    @Environment(AppEnvironment.self) private var environment
    @Environment(\.dismiss) private var dismiss

    @State private var passkeys: [PasskeySummary] = []
    @State private var isLoading = true
    @State private var isAdding = false
    @State private var message: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Button {
                        add()
                    } label: {
                        Label(isAdding ? "Adding…" : "Add a passkey", systemImage: "person.badge.key")
                    }
                    .disabled(isAdding)
                    .accessibilityIdentifier("passkeys-add")
                } footer: {
                    Text("A passkey signs you in to Code Monet and the other Fenton apps with Face ID, no email needed.")
                }

                if let message {
                    Section { Text(message).foregroundStyle(.secondary) }
                }

                Section("Your passkeys") {
                    if isLoading {
                        ProgressView()
                    } else if passkeys.isEmpty {
                        Text("None yet").foregroundStyle(.secondary)
                    } else {
                        ForEach(passkeys) { passkey in
                            PasskeyRow(passkey: passkey)
                        }
                        .onDelete(perform: remove)
                    }
                }
            }
            .navigationTitle("Passkeys")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
            .task { await reload() }
        }
    }

    private func reload() async {
        defer { isLoading = false }
        do {
            passkeys = try await environment.auth.passkeys()
        } catch {
            message = PasskeyErrorPresentation.message(for: error) ?? message
        }
    }

    private func add() {
        message = nil
        isAdding = true
        Task {
            defer { isAdding = false }
            do {
                try await environment.auth.addPasskey(authenticator: PasskeySheet.authenticator())
                message = "Passkey added."
                await reload()
            } catch {
                message = PasskeyErrorPresentation.message(for: error)
            }
        }
    }

    private func remove(at offsets: IndexSet) {
        let removed = offsets.map { passkeys[$0] }
        passkeys.remove(atOffsets: offsets)
        Task {
            for passkey in removed {
                do {
                    try await environment.auth.removePasskey(id: passkey.id)
                } catch {
                    message = PasskeyErrorPresentation.message(for: error)
                }
            }
            await reload()
        }
    }
}

private struct PasskeyRow: View {
    let passkey: PasskeySummary

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Added \(Self.day(passkey.createdAt)) from \(passkey.createdByClient)")
            if let lastUsed = passkey.lastUsedAt {
                Text("Last used \(Self.day(lastUsed))")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .combine)
    }

    /// Identity sends ISO 8601 timestamps; show the date part.
    static func day(_ timestamp: String) -> String {
        String(timestamp.prefix(10))
    }
}
