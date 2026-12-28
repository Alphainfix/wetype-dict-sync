import Foundation
import NaturalLanguage

// For every input line (one word), print: <number of tokens>\t<token lengths joined by ','>\t<name tags>
// A name tag is <tag>:<length in characters> (PersonalName, PlaceName, OrganizationName), joined by ','.
let tokenizer = NLTokenizer(unit: .word)
tokenizer.setLanguage(.simplifiedChinese)
let tagger = NLTagger(tagSchemes: [.nameType, .lexicalClass])
var out = ""
while let line = readLine(strippingNewline: true) {
    let s = line
    tokenizer.string = s
    var lens: [Int] = []
    tokenizer.enumerateTokens(in: s.startIndex..<s.endIndex) { r, _ in
        lens.append(s[r].count)
        return true
    }
    tagger.string = s
    tagger.setLanguage(.simplifiedChinese, range: s.startIndex..<s.endIndex)
    var names: [String] = []
    tagger.enumerateTags(in: s.startIndex..<s.endIndex, unit: .word, scheme: .nameType, options: [.joinNames]) { tag, r in
        if let t = tag, t != .otherWord { names.append("\(t.rawValue):\(s[r].count)") }
        return true
    }
    out += "\(lens.count)\t\(lens.map(String.init).joined(separator: ","))\t\(names.joined(separator: ","))\n"
    if out.utf8.count > 1 << 16 { FileHandle.standardOutput.write(out.data(using: .utf8)!); out = "" }
}
FileHandle.standardOutput.write(out.data(using: .utf8)!)
