

# Retrieve sitemap from https://glosbe.com/sitemap.xml and download from the url a usable sitemap
# Keep in mind the sitemap exists as distinct .gz files within the sitemap.xml file, so we need to parse the sitemap.xml file and download each .gz file separately.
def retrieve_sitemap(url):


#Retrieve all releveant urls from the sitemap.xml file that contain the {from} language and the {to} language alone with a maximum number of urls to retrieve
#it should be in form glosbe.com/{from}/{to}/.*
#this should be done by calling retrieve_sitemap(url) and then parsing the sitemap.xml file to extract the relevant urls
def retrieve_relevant_urls(url, from_lang, to_lang, max_urls):


