class Character:
    def __init__(self, hp, mp):
        self.hp = hp
        self.mp = mp
        
    def eat(self):
        self.hp += 1
        print("Eat", self.hp)
        
class Elf(Character):
    def __init__(self, hp, mp = 10):
        super().__init__(hp, mp)  # Call the parent class (Character) initializer
        self.charisma = 5
       
dic = {"hp" : 11
        }

Conasse = Elf(**dic)
print(Conasse.hp)
Conasse.eat()
