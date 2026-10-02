import pytest
import tempfile
import yaml
from pathlib import Path

from tourism_ssdss.knowledge.taxonomy_mapper import TaxonomyMapper, UnresolvedTaxonomyMappingError

@pytest.fixture
def temp_mapping_file():
    with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.yaml') as f:
        mapping_data = {
            "mappings": {
                "Accommodation": {
                    "count": "business_count_Accommodation",
                    "density": "business_density_Accommodation"
                },
                "distance_to_bus_station_m": {
                    "passthrough": "distance_to_bus_station_m"
                }
            }
        }
        yaml.dump(mapping_data, f)
        path = f.name
    
    yield Path(path)
    Path(path).unlink()

def test_resolve_valid_column(temp_mapping_file):
    mapper = TaxonomyMapper(mapping_config_path=temp_mapping_file)
    col = mapper.resolve_column("Accommodation", "count")
    assert col == "business_count_Accommodation"
    
def test_resolve_unknown_entity(temp_mapping_file):
    mapper = TaxonomyMapper(mapping_config_path=temp_mapping_file)
    with pytest.raises(UnresolvedTaxonomyMappingError):
        mapper.resolve_column("UnknownCategory", "count")
        
def test_resolve_unknown_metric(temp_mapping_file):
    mapper = TaxonomyMapper(mapping_config_path=temp_mapping_file)
    with pytest.raises(UnresolvedTaxonomyMappingError):
        mapper.resolve_column("Accommodation", "distance")

def test_resolve_passthrough(temp_mapping_file):
    mapper = TaxonomyMapper(mapping_config_path=temp_mapping_file)
    col = mapper.resolve_passthrough("distance_to_bus_station_m")
    assert col == "distance_to_bus_station_m"
