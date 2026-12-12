import Cocoa
import EventKit
import Foundation

// --------------------------------------------------------------------- models

struct Desired: Codable {
    let key: String
    let title: String
    let start: String
    let end: String
    let allDay: Bool
    let location: String?
    let notes: String?
}

struct Payload: Codable {
    let generated: String
    let person: String
    let events: [Desired]
    let warnings: [String]
    let unmapped: [String]
    let guessed: [String]
}

struct Summary: Codable {
    var calendar: String = ""
    var created: Int = 0
    var updated: Int = 0
    var deleted: Int = 0
    var unchanged: Int = 0
    var desired: Int = 0
    var fetchedFile: String? = nil
    var fetchNote: String? = nil
    var warnings: [String] = []
    var unmapped: [String] = []
    var guessed: [String] = []
    var workbookAgeDays: Int? = nil
    var stale: Bool = false
    var error: String? = nil
    var ok: Bool = false
}

// ------------------------------------------------------------------- helpers

let fm = FileManager.default
let home = fm.homeDirectoryForCurrentUser
let root = home.appendingPathComponent("BiochemSync")
let cacheDir = root.appendingPathComponent("cache")
let resources = Bundle.main.resourceURL ?? root.appendingPathComponent("resources")
let logPath = root.appendingPathComponent("last-run.log")
let summaryPath = root.appendingPathComponent("cache/last-summary.json")

func log(_ s: String) {
    print(s)
    if let data = (s + "\n").data(using: .utf8) {
        if let fh = try? FileHandle(forWritingTo: logPath) {
            fh.seekToEndOfFile()
            fh.write(data)
            try? fh.close()
        } else {
            try? data.write(to: logPath)
        }
    }
}

func run(_ path: String, _ args: [String]) -> (Int32, String) {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: path)
    p.arguments = args
    let pipe = Pipe()
    p.standardOutput = pipe
    p.standardError = pipe
    do { try p.run() } catch { return (-1, "spawn failed: \(error)") }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    p.waitUntilExit()
    return (p.terminationStatus, String(data: data, encoding: .utf8) ?? "")
}

func pythonPath() -> String {
    for candidate in ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"] {
        if fm.isExecutableFile(atPath: candidate) { return candidate }
    }
    return "/usr/bin/python3"
}

func parseISO(_ s: String) -> Date? {
    let f = DateFormatter()
    f.locale = Locale(identifier: "en_US_POSIX")
    f.timeZone = TimeZone.current
    f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
    return f.date(from: s)
}

func marker(in notes: String?) -> String? {
    guard let n = notes else { return nil }
    for line in n.split(separator: "\n") where line.hasPrefix("biochem-sync-id:") {
        return line.replacingOccurrences(of: "biochem-sync-id:", with: "")
            .trimmingCharacters(in: .whitespaces)
    }
    return nil
}

func stripMarker(_ notes: String?) -> String {
    guard let n = notes else { return "" }
    return n.split(separator: "\n", omittingEmptySubsequences: false)
        .filter { !$0.hasPrefix("biochem-sync-id:") }
        .joined(separator: "\n")
        .trimmingCharacters(in: .whitespacesAndNewlines)
}

func notify(_ title: String, _ body: String) {
    let script = "display notification \"\(body.replacingOccurrences(of: "\"", with: "\\\""))\" with title \"\(title.replacingOccurrences(of: "\"", with: "\\\""))\""
    _ = run("/usr/bin/osascript", ["-e", script])
}

// ------------------------------------------------------------------ arguments

var args = Array(CommandLine.arguments.dropFirst())
var listOnly = false
var noFetch = false
var eventsPath: String? = nil

while let a = args.first {
    switch a {
    case "--list-calendars": listOnly = true; args.removeFirst()
    case "--no-fetch": noFetch = true; args.removeFirst()
    case "--events":
        args.removeFirst()
        eventsPath = args.first
        if !args.isEmpty { args.removeFirst() }
    default:
        eventsPath = a
        args.removeFirst()
    }
}

var summary = Summary()

// ----------------------------------------------------------------- EventKit

let store = EKEventStore()

func ensureAccess() -> Bool {
    if #available(macOS 14.0, *) {
        if EKEventStore.authorizationStatus(for: .event) == .fullAccess { return true }
        let sem = DispatchSemaphore(value: 0)
        var granted = false
        store.requestFullAccessToEvents { ok, err in
            granted = ok
            if let e = err { log("access error: \(e.localizedDescription)") }
            sem.signal()
        }
        sem.wait()
        return granted
    } else {
        if EKEventStore.authorizationStatus(for: .event) == .authorized { return true }
        let sem = DispatchSemaphore(value: 0)
        var granted = false
        store.requestAccess(to: .event) { ok, _ in
            granted = ok
            sem.signal()
        }
        sem.wait()
        return granted
    }
}

func calendarsList() -> String {
    let cals = store.calendars(for: .event)
    var lines = ["Available calendars (title  |  source):"]
    for c in cals.sorted(by: { $0.title.lowercased() < $1.title.lowercased() }) {
        lines.append("  \(c.title)  |  \(c.source.title)")
    }
    return lines.joined(separator: "\n")
}

guard ensureAccess() else {
    summary.error = "Calendar access was denied. Grant it in System Settings > Privacy & Security > Calendars."
    log("ERROR: \(summary.error!)")
    exit(3)
}

if listOnly {
    print(calendarsList())
    exit(0)
}

// 1. Fetch + parse (unless a pre-built events.json was supplied)
var payloadPath = eventsPath

if payloadPath == nil {
    if !noFetch {
        let fetcher = resources.appendingPathComponent("fetch_schedule.py").path
        let (code, out) = run(pythonPath(), [fetcher, "--out-dir", cacheDir.path])
        log("fetch: \(out.trimmingCharacters(in: .whitespacesAndNewlines))")
        if code != 0 {
            summary.fetchNote = "fetch exited \(code); falling back to last local copy"
        }
    }
    let inputs = scheduleInputs()
    guard !inputs.isEmpty else {
        summary.error = "No schedule file found. Run with --events <file> or check the fetch step."
        log("ERROR: \(summary.error!)")
        exit(4)
    }
    summary.fetchedFile = inputs.map { $0.lastPathComponent }.joined(separator: " + ")

    if let mt = try? inputs[0].resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate {
        let days = Calendar.current.dateComponents([.day], from: mt, to: Date()).day ?? 0
        summary.workbookAgeDays = days
        summary.stale = days > 8
    }

    let parser = resources.appendingPathComponent("parse_schedule.py").path
    let codes = resources.appendingPathComponent("codes.json").path
    let outJSON = cacheDir.appendingPathComponent("events.json").path
    let person = codesPerson(codesPath: codes)
    let (pcode, pout) = run(pythonPath(), [parser] + inputs.map { $0.path } + [
        "--codes", codes,
        "--out", outJSON,
        "--person", person
    ])
    log("parse: \(pout.trimmingCharacters(in: .whitespacesAndNewlines))")
    if pcode != 0 {
        summary.error = "Parsing failed. See last-run.log."
        log("ERROR: \(summary.error!)")
        exit(5)
    }
    payloadPath = outJSON
}

func codesPerson(codesPath: String) -> String {
    guard let d = try? Data(contentsOf: URL(fileURLWithPath: codesPath)),
          let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
          let p = j["person"] as? String else { return "Zhang,Yianna" }
    return p
}

func scheduleInputs() -> [URL] {
    func mtime(_ u: URL) -> Date {
        (try? u.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate) ?? .distantPast
    }
    var xlsx: [URL] = []
    if let items = try? fm.contentsOfDirectory(at: cacheDir, includingPropertiesForKeys: [.contentModificationDateKey]) {
        xlsx += items.filter { $0.pathExtension.lowercased() == "xlsx" }
    }
    let downloads = home.appendingPathComponent("Downloads")
    if let items = try? fm.contentsOfDirectory(at: downloads, includingPropertiesForKeys: [.contentModificationDateKey]) {
        xlsx += items.filter {
            $0.pathExtension.lowercased() == "xlsx" &&
            $0.lastPathComponent.lowercased().contains("biochemistry")
        }
    }
    if let newest = xlsx.max(by: { mtime($0) < mtime($1) }) {
        return [newest]
    }
    // Fall back to per-tab CSV exports dropped in the cache folder
    if let items = try? fm.contentsOfDirectory(at: cacheDir, includingPropertiesForKeys: [.contentModificationDateKey]) {
        let csvs = items.filter { $0.pathExtension.lowercased() == "csv" }
        if !csvs.isEmpty { return csvs.sorted { mtime($0) < mtime($1) } }
    }
    return []
}

guard let pp = payloadPath,
      let data = fm.contents(atPath: pp),
      let payload = try? JSONDecoder().decode(Payload.self, from: data) else {
    summary.error = "Could not read events JSON at \(payloadPath ?? "(none)")"
    log("ERROR: \(summary.error!)")
    try? JSONEncoder().encode(summary).write(to: summaryPath)
    exit(6)
}

summary.warnings = payload.warnings
summary.unmapped = payload.unmapped
summary.guessed = payload.guessed
summary.desired = payload.events.count

if summary.stale, let d = summary.workbookAgeDays {
    summary.warnings.append("Workbook is \(d) days old — the download probably failed. Calendar was updated from the last good copy.")
}

if payload.events.isEmpty {
    summary.error = "Parsed zero events — refusing to wipe the calendar."
    log("ERROR: \(summary.error!)")
    try? JSONEncoder().encode(summary).write(to: summaryPath)
    exit(7)
}

// 2. Find the target calendar
let codesPath = resources.appendingPathComponent("codes.json").path
var targetName = "yiannazhang01@gmail.com"
if let d = fm.contents(atPath: codesPath),
   let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
   let t = j["target_calendar"] as? String {
    targetName = t
}

let allCals = store.calendars(for: .event)
guard let cal = allCals.first(where: {
    $0.title.compare(targetName, options: .caseInsensitive) == .orderedSame
}) ?? allCals.first(where: {
    $0.title.lowercased().contains(targetName.lowercased())
}) else {
    summary.error = "Calendar '\(targetName)' not found.\n\n\(calendarsList())"
    log("ERROR: \(summary.error!)")
    try? JSONEncoder().encode(summary).write(to: summaryPath)
    exit(8)
}
summary.calendar = cal.title

// 3. Pull existing synced events around the window
let starts = payload.events.compactMap { parseISO($0.start) }
let ends = payload.events.compactMap { parseISO($0.end) }
let pad: TimeInterval = 60 * 60 * 24 * 120
let windowStart = (starts.min() ?? Date()).addingTimeInterval(-pad)
let windowEnd = (ends.max() ?? Date()).addingTimeInterval(pad)

let predicate = store.predicateForEvents(withStart: windowStart, end: windowEnd, calendars: [cal])
let existing = store.events(matching: predicate).filter { marker(in: $0.notes) != nil }

var byKey: [String: EKEvent] = [:]
for ev in existing {
    if let k = marker(in: ev.notes) { byKey[k] = ev }
}

// 4. Upsert
var wanted = Set<String>()

for d in payload.events {
    guard let s = parseISO(d.start), let e = parseISO(d.end) else {
        log("skip (bad date): \(d.key)"); continue
    }
    wanted.insert(d.key)

    if let ev = byKey[d.key] {
        let same = ev.startDate == s && ev.endDate == e && ev.title == d.title
            && (ev.location ?? "") == (d.location ?? "")
            && stripMarker(ev.notes) == stripMarker(d.notes)
            && ev.isAllDay == d.allDay
        if same { summary.unchanged += 1; continue }

        ev.startDate = s
        ev.endDate = e
        ev.title = d.title
        ev.location = d.location
        ev.notes = d.notes
        ev.isAllDay = d.allDay
        if (try? store.save(ev, span: .thisEvent, commit: true)) != nil {
            summary.updated += 1
        } else {
            log("update failed: \(d.key)")
        }
    } else {
        let ev = EKEvent(eventStore: store)
        ev.calendar = cal
        ev.title = d.title
        ev.startDate = s
        ev.endDate = e
        ev.isAllDay = d.allDay
        ev.location = d.location
        ev.notes = d.notes
        if (try? store.save(ev, span: .thisEvent, commit: true)) != nil {
            summary.created += 1
        } else {
            log("create failed: \(d.key)")
        }
    }
}

// 5. Remove events this tool owns that are gone from the schedule
for (key, ev) in byKey where !wanted.contains(key) {
    if (try? store.remove(ev, span: .thisEvent, commit: true)) != nil {
        summary.deleted += 1
    } else {
        log("delete failed: \(key)")
    }
}

summary.ok = true
try? JSONEncoder().encode(summary).write(to: summaryPath)

if !summary.guessed.isEmpty || !summary.unmapped.isEmpty {
    writeReview(payload: payload, summary: summary)
}

log("""
DONE  \(summary.calendar)
  created \(summary.created) | updated \(summary.updated) | unchanged \(summary.unchanged) | deleted \(summary.deleted) | desired \(summary.desired)
  workbook: \(summary.fetchedFile ?? "?") (\(summary.workbookAgeDays ?? 0) days old)
  unmapped: \(summary.unmapped.isEmpty ? "none" : summary.unmapped.joined(separator: ", "))
  guessed:  \(summary.guessed.isEmpty ? "none" : summary.guessed.joined(separator: ", "))
""")

var body = "\(summary.created) new, \(summary.updated) updated, \(summary.deleted) removed"
if !summary.unmapped.isEmpty { body += " · \(summary.unmapped.count) unmapped" }
let title = summary.stale ? "Biochem sync — using an OLD copy" : "Biochem schedule synced"
notify(title, body)

func writeReview(payload: Payload, summary: Summary) {
    var lines: [String] = []
    lines.append("# Codes to review")
    lines.append("")
    lines.append("Generated \(Date()). These mappings were guessed from the sheet because")
    lines.append("they aren't in the Legend tab. Fix them in `resources/codes.json` and re-sync.")
    lines.append("")
    if !summary.unmapped.isEmpty {
        lines.append("## Unmapped — not in codes.json at all")
        for c in summary.unmapped { lines.append("- `\(c)`") }
        lines.append("")
    }
    let guessedEvents = payload.events.filter {
        $0.notes?.contains("⚑") == true
    }
    if !guessedEvents.isEmpty {
        lines.append("## Guessed mappings")
        lines.append("")
        lines.append("| Code | When | Current guess |")
        lines.append("|---|---|---|")
        for e in guessedEvents.prefix(200) {
            let duty = (e.notes ?? "").split(separator: "\n")
                .first(where: { $0.hasPrefix("Duties:") })
                .map { $0.replacingOccurrences(of: "Duties:", with: "").trimmingCharacters(in: .whitespaces) } ?? ""
            let when = String(e.start.prefix(10))
            lines.append("| `\(e.title)` | \(when) | \(duty) |")
        }
        lines.append("")
    }
    lines.append("Either fix the time/duties, or add `\"skip\": true` to hide a code.")
    let path = root.appendingPathComponent("REVIEW.md")
    try? lines.joined(separator: "\n").write(to: path, atomically: true, encoding: .utf8)
}
