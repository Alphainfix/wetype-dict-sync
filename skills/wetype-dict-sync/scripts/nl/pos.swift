import Foundation
import NaturalLanguage
print("schemes:", NLTagger.availableTagSchemes(for: .word, language: .simplifiedChinese).map { $0.rawValue })
let tagger = NLTagger(tagSchemes: [.lexicalClass])
while let line = readLine(strippingNewline: true) {
    tagger.string = line
    tagger.setLanguage(.simplifiedChinese, range: line.startIndex..<line.endIndex)
    var parts: [String] = []
    tagger.enumerateTags(in: line.startIndex..<line.endIndex, unit: .word, scheme: .lexicalClass, options: []) { tag, r in
        parts.append("\(line[r])/\(tag?.rawValue ?? "-")")
        return true
    }
    print(parts.joined(separator: " "))
}
