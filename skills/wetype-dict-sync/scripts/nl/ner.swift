import Foundation
import NaturalLanguage
// stdin: one word per line. stdout: per word, the name tags that cover exactly the word inside two carrier sentences
// (one where a person would fit, one where a place would fit), and standing alone.
let carriers: [(String, String)] = [("昨天", "和我一起去了学校。"), ("我们明天去", "那边看看。")]
let tagger = NLTagger(tagSchemes: [.nameType])
func tagExact(_ pre: String, _ w: String, _ post: String) -> String {
    let s = pre + w + post
    tagger.string = s
    tagger.setLanguage(.simplifiedChinese, range: s.startIndex..<s.endIndex)
    let a = s.index(s.startIndex, offsetBy: pre.count)
    let b = s.index(a, offsetBy: w.count)
    var res = "-"
    tagger.enumerateTags(in: s.startIndex..<s.endIndex, unit: .word, scheme: .nameType, options: [.joinNames, .omitWhitespace, .omitPunctuation]) { tag, r in
        if let t = tag, t == .personalName || t == .placeName || t == .organizationName {
            if r.lowerBound == a && r.upperBound == b { res = String(t.rawValue.prefix(2)) }
            else if r.overlaps(a..<b) && res == "-" { res = "~" + String(t.rawValue.prefix(2)) }
        }
        return true
    }
    return res
}
while let line = readLine(strippingNewline: true) {
    if line.isEmpty { print("-\t-\t-"); continue }
    print(tagExact("", line, "") + "\t" + tagExact(carriers[0].0, line, carriers[0].1) + "\t" + tagExact(carriers[1].0, line, carriers[1].1))
}
